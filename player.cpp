#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <mmsystem.h>
#include <shlwapi.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <wrl/client.h>
#include <zlib.h>
#include <algorithm>
#include <chrono>
#include <vector>
#include <cstdio>
#include <cstdint>
#include <cstring>
using Microsoft::WRL::ComPtr;
using Bytes = std::vector<BYTE>;
using Clock = std::chrono::steady_clock;
extern "C" HRESULT WINAPI MFCreateMFByteStreamOnStream(IStream*, IMFByteStream**);

static void require(bool ok) { if (!ok) throw E_FAIL; }
static void check(HRESULT hr) { if (FAILED(hr)) throw hr; }
struct Blob {
    const BYTE* data;
    size_t size;
    explicit Blob(int id) {
        auto r = FindResourceW(nullptr, MAKEINTRESOURCEW(id), MAKEINTRESOURCEW(10));
        require(r != nullptr);
        size = SizeofResource(nullptr,r);
        data = static_cast<const BYTE*>(LockResource(LoadResource(nullptr,r)));
        require(data && size);
    }
};

constexpr unsigned W=320, H=180, cells=W*H, fps=60, tile=12;
struct Movie {
    Blob src{101};
    unsigned count, levels, cached=UINT32_MAX;
    Bytes frames;
    DWORD number(size_t offset) const {
        DWORD value;
        require(offset+4 <= src.size);
        memcpy(&value,src.data+offset,4);
        return value;
    }
    Movie() {
        count=number(4);
        levels = memcmp(src.data,"ASC2",4)==0 ? 16 : 8;
        require((levels==16 || memcmp(src.data,"ASC1",4)==0) && count>0 && count<10000000);
    }
    // 按播放时钟定位，每次最多解压一秒。校验完整字符矩阵后再交给绘制函数。
    const BYTE* frame(unsigned index) {
        index=std::min(index,count-1);
        unsigned block=index/fps;
        if (block!=cached) {
            size_t table=8+levels*tile*tile+12*block;
            size_t start=number(table), length=number(table+4);
            require(start+length<=src.size);
            uLongf size=std::min(fps,count-block*fps)*cells;
            frames.resize(size);
            require(uncompress(frames.data(), &size, src.data+start, length)==Z_OK && size==frames.size());
            for (unsigned i=cells;i<size;++i) frames[i]^=frames[i-cells];
            require(crc32(0,frames.data(),size)==number(table+8));
            require(*std::max_element(frames.begin(),frames.end())<levels);
            cached=block;
        }
        return frames.data()+(index%fps)*cells;
    }
};

// 将内嵌 M4A 在内存中解码为 PCM，不生成外部媒体文件。
struct Audio {
    WAVEFORMATEX format{};
    Bytes pcm;
    HWAVEOUT device=nullptr;
    WAVEHDR header{};
    DWORD base=0;
    bool paused=true;
    Clock::time_point started;
    void decode() {
        Blob audio(102);
        ComPtr<IStream> stream;
        stream.Attach(SHCreateMemStream(audio.data,(UINT)audio.size));
        require(stream.Get()!=nullptr);
        ComPtr<IMFByteStream> bytes;
        check(MFCreateMFByteStreamOnStream(stream.Get(),&bytes));
        ComPtr<IMFSourceReader> reader;
        check(MFCreateSourceReaderFromByteStream(bytes.Get(),nullptr,&reader));
        ComPtr<IMFMediaType> type, actual;
        check(MFCreateMediaType(&type));
        check(type->SetGUID(MF_MT_MAJOR_TYPE,MFMediaType_Audio));
        check(type->SetGUID(MF_MT_SUBTYPE,MFAudioFormat_PCM));
        constexpr DWORD track=MF_SOURCE_READER_FIRST_AUDIO_STREAM;
        check(reader->SetCurrentMediaType(track,nullptr,type.Get()));
        check(reader->GetCurrentMediaType(track,&actual));
        WAVEFORMATEX *fmt=nullptr;
        UINT32 size;
        check(MFCreateWaveFormatExFromMFMediaType(actual.Get(),&fmt,&size));
        format=*fmt;
        CoTaskMemFree(fmt);
        require(format.nChannels<=2 && format.wBitsPerSample==16 && format.nSamplesPerSec);
        format.wFormatTag=WAVE_FORMAT_PCM;
        format.cbSize=0;
        for (;;) {
            DWORD flags=0;
            ComPtr<IMFSample> sample;
            check(reader->ReadSample(track,0,nullptr,&flags,nullptr,&sample));
            require(!(flags&MF_SOURCE_READERF_ERROR));
            if (sample) {
                ComPtr<IMFMediaBuffer> buf;
                check(sample->ConvertToContiguousBuffer(&buf));
                BYTE *p;
                DWORD n;
                check(buf->Lock(&p,nullptr,&n));
                pcm.insert(pcm.end(),p,p+n);
                buf->Unlock();
            }
            if (flags&MF_SOURCE_READERF_ENDOFSTREAM) break;
        }
        require(!pcm.empty() && pcm.size()<UINT32_MAX);
    }
    DWORD total() const { return DWORD(pcm.size()/format.nBlockAlign); }
    DWORD position() const {
        if (!device) {
            double elapsed=paused?0:std::chrono::duration<double>(Clock::now()-started).count();
            return std::min(total(),base+DWORD(elapsed*format.nSamplesPerSec));
        }
        if (header.dwFlags&WHDR_DONE) return total();
        MMTIME t{};
        t.wType=TIME_SAMPLES;
        if (waveOutGetPosition(device,&t,sizeof(t))!=MMSYSERR_NOERROR) return base;
        uint64_t n=t.wType==TIME_BYTES?t.u.cb/format.nBlockAlign:
            t.wType==TIME_MS?uint64_t(t.u.ms)*format.nSamplesPerSec/1000:t.u.sample;
        return DWORD(std::min<uint64_t>(total(),base+n));
    }
    void clear() {
        if (device) {
            waveOutReset(device);
            if (header.dwFlags&WHDR_PREPARED)
                waveOutUnprepareHeader(device,&header,sizeof(header));
            waveOutClose(device);
            device=nullptr;
        }
    }
    void play(DWORD sample, bool hold, bool silent=false) {
        clear();
        base=sample>=total()?0:sample;
        paused=hold;
        started=Clock::now();
        if (silent || waveOutOpen(&device,WAVE_MAPPER,&format,0,0,CALLBACK_NULL)!=MMSYSERR_NOERROR) {
            device=nullptr;
            return;
        }
        if (hold) waveOutPause(device);
        header={};
        DWORD offset=base*format.nBlockAlign;
        header.lpData=(char*)pcm.data()+offset;
        header.dwBufferLength=DWORD(pcm.size())-offset;
        require(waveOutPrepareHeader(device,&header,sizeof(header))==0);
        require(waveOutWrite(device,&header,sizeof(header))==0);
    }
    void toggle() {
        if (position()>=total()) { play(0,false); return; }
        if (device) {
            if (paused) waveOutRestart(device); else waveOutPause(device);
        } else {
            base=position();
            started=Clock::now();
        }
        paused=!paused;
    }
    ~Audio() { clear(); }
};

struct Canvas {
    struct { BITMAPINFOHEADER header; RGBQUAD colors[256]; } info{};
    Bytes glyphs, image;
    int k=0;
    Canvas() {
        for (int i=0;i<256;++i) info.colors[i]={(BYTE)i,(BYTE)i,(BYTE)i,0};
    }
    // 先对字模作面积平均，避免缩小窗口时笔画消失。
    void resize(const Movie& movie,int side) {
        if (side==k) return;
        k=side;
        glyphs.resize(movie.levels*k*k);
        image.resize(cells*k*k);
        auto& h=info.header;
        h.biSize=sizeof(h); h.biWidth=W*k; h.biHeight=-int(H)*k;
        h.biPlanes=1; h.biBitCount=8;
        for (unsigned g=0;g<movie.levels;++g) for (int y=0;y<k;++y) for(int x=0;x<k;++x) {
            int sum=0;
            for(int j=0;j<12;++j) for(int i=0;i<12;++i)
                sum+=movie.src.data[8+g*144+((12*y+j)/k)*12+(12*x+i)/k]-16;
            glyphs[(g*k+y)*k+x]=BYTE((sum*255+15768)/(144*219));
        }
    }
    void draw(const BYTE* grid) {
        for (unsigned y=0;y<H;++y) for (unsigned x=0;x<W;++x) {
            BYTE* out=image.data()+(y*k*W+x)*k;
            const BYTE* in=glyphs.data()+grid[y*W+x]*k*k;
            for(int j=0;j<k;++j) memcpy(out+j*W*k,in+j*k,k);
        }
    }
    void show(HDC dc, int w, int h) {
        int dw=std::min(w,h*16/9), dh=dw*9/16;
        SetStretchBltMode(dc,COLORONCOLOR);
        StretchDIBits(dc,(w-dw)/2,(h-dh)/2,dw,dh,0,0,W*k,H*k,image.data(),
            reinterpret_cast<BITMAPINFO*>(&info),DIB_RGB_COLORS,SRCCOPY);
    }
};

struct App {
    Movie movie;
    Audio audio;
    Canvas canvas;
    bool fullscreen=false, failed=false;
    WINDOWPLACEMENT saved{sizeof(WINDOWPLACEMENT),0,0,{},{},{}};
    unsigned last=UINT32_MAX;

    unsigned index() const {
        return std::min(movie.count-1,unsigned(uint64_t(audio.position())*fps/audio.format.nSamplesPerSec));
    }
    void screen(HWND wnd) {
        if (!fullscreen) {
            GetWindowPlacement(wnd,&saved);
            MONITORINFO monitor{};
            monitor.cbSize=sizeof(monitor);
            GetMonitorInfoW(MonitorFromWindow(wnd,MONITOR_DEFAULTTONEAREST),&monitor);
            RECT r=monitor.rcMonitor;
            SetWindowLongW(wnd,GWL_STYLE,WS_POPUP|WS_VISIBLE);
            SetWindowPos(wnd,HWND_TOP,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_FRAMECHANGED);
        } else {
            SetWindowLongW(wnd,GWL_STYLE,WS_OVERLAPPEDWINDOW|WS_VISIBLE);
            SetWindowPlacement(wnd,&saved);
            SetWindowPos(wnd,nullptr,0,0,0,0,SWP_NOMOVE|SWP_NOSIZE|SWP_NOZORDER|SWP_FRAMECHANGED);
        }
        fullscreen=!fullscreen;
    }
    void caption(HWND wnd) {
        SetWindowTextW(wnd, audio.paused ? L"初见  /  已暂停     Space 继续" :
            !audio.device ? L"初见  /  未找到音频设备，静音播放" :
            L"初见  /  ASCII 4K     Space 暂停    ← → 5 秒    F 全屏    Home 重播");
    }
    LRESULT event(HWND wnd,UINT msg,WPARAM key,LPARAM param) {
        switch (msg) {
        case WM_KEYDOWN:
            if ((param & (1L<<30)) && key!=VK_LEFT && key!=VK_RIGHT) return 0;
            if (key==VK_ESCAPE) {
                if (fullscreen) screen(wnd); else DestroyWindow(wnd);
                return 0;
            }
            if (key=='F' || key==VK_F11) screen(wnd);
            if (key==VK_SPACE) audio.toggle();
            if (key==VK_HOME) audio.play(0,false);
            if (key==VK_LEFT || key==VK_RIGHT) {
                int64_t next=int64_t(audio.position())+(key==VK_LEFT?-5LL:5LL)*audio.format.nSamplesPerSec;
                audio.play(DWORD(std::clamp<int64_t>(next,0,audio.total()-1)),audio.paused);
            }
            caption(wnd);
            InvalidateRect(wnd,nullptr,FALSE);
            return 0;
        case WM_LBUTTONDBLCLK: screen(wnd); return 0;
        case WM_TIMER:
            if (audio.position()>=audio.total() && !audio.paused) {
                if (!audio.device) audio.base=audio.total();
                audio.paused=true;
                SetWindowTextW(wnd,L"初见  /  播放结束     Space 重播");
            }
            if (!IsIconic(wnd) && last!=index()) InvalidateRect(wnd,nullptr,FALSE);
            return 0;
        case WM_PAINT: {
            RECT r;
            GetClientRect(wnd,&r);
            int w=r.right,h=r.bottom;
            last=index();
            canvas.resize(movie,std::clamp(std::min(w/320,h/180),1,12));
            canvas.draw(movie.frame(last));
            PAINTSTRUCT paint;
            HDC dc=BeginPaint(wnd,&paint);
            canvas.show(dc,w,h);
            EndPaint(wnd,&paint);
            return 0;
        }
        case WM_DESTROY: PostQuitMessage(0); return 0;
        }
        return DefWindowProcW(wnd,msg,key,param);
    }
    static LRESULT CALLBACK route(HWND wnd,UINT msg,WPARAM key,LPARAM param) {
        if (msg==WM_NCCREATE) {
            auto create=reinterpret_cast<CREATESTRUCTW*>(param);
            SetWindowLongPtrW(wnd,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(create->lpCreateParams));
        }
        auto app=reinterpret_cast<App*>(GetWindowLongPtrW(wnd,GWLP_USERDATA));
        if (!app) return DefWindowProcW(wnd,msg,key,param);
        try { return app->event(wnd,msg,key,param); }
        catch (...) { app->failed=true; PostQuitMessage(1); return 0; }
    }
    void run(HINSTANCE instance, bool test=false) {
        WNDCLASSW wc{};
        wc.style=CS_HREDRAW|CS_VREDRAW|CS_DBLCLKS;
        wc.hInstance=instance;
        wc.lpfnWndProc=route;
        wc.lpszClassName=L"AsciiCinema";
        wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
        wc.hbrBackground=(HBRUSH)GetStockObject(BLACK_BRUSH);
        require(RegisterClassW(&wc)!=0);
        RECT work{};
        SystemParametersInfoW(SPI_GETWORKAREA,0,&work,0);
        int k=std::clamp(std::min((work.right-work.left-32)/320L,(work.bottom-work.top-64)/180L),1L,4L);
        RECT r{0,0,320*k,180*k};
        AdjustWindowRect(&r,WS_OVERLAPPEDWINDOW,FALSE);
        int w=r.right-r.left,h=r.bottom-r.top;
        HWND wnd=CreateWindowW(wc.lpszClassName,L"初见",WS_OVERLAPPEDWINDOW,
            (work.left+work.right-w)/2,(work.top+work.bottom-h)/2,w,h,nullptr,nullptr,instance,this);
        require(wnd!=nullptr);
        if (test) {
            audio.play(0,true);
            SendMessageW(wnd,WM_KEYDOWN,VK_RIGHT,0);
            unsigned expected=index();
            if (audio.total()>5*audio.format.nSamplesPerSec && movie.count>5*fps)
                require(expected==5*fps);
            SendMessageW(wnd,WM_PAINT,0,0);
            require(last==expected && !canvas.image.empty());
            SendMessageW(wnd,WM_KEYDOWN,VK_LEFT,0);
            require(index()==0);
            SendMessageW(wnd,WM_KEYDOWN,VK_SPACE,0);
            require(!audio.paused);
            SendMessageW(wnd,WM_KEYDOWN,VK_SPACE,0);
            require(audio.paused);
            DestroyWindow(wnd);
            require(!failed);
            puts("window controls OK");
            return;
        }
        audio.play(0,false);
        caption(wnd);
        ShowWindow(wnd,SW_SHOW);
        timeBeginPeriod(1);
        require(SetTimer(wnd,1,8,nullptr)!=0);
        MSG msg;
        while (GetMessageW(&msg,nullptr,0,0)>0) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        timeEndPeriod(1);
        require(!failed);
    }
    // 静默自检：逐组检查 CRC、还原 4K 样帧、验证暂停和跳转。
    void verify() {
        for (unsigned i=0;i<movie.count;i+=fps) movie.frame(i);
        canvas.resize(movie,12);
        canvas.draw(movie.frame(72*fps));
        printf("frames=%u audio_samples=%lu hz=%lu image_crc=%08lx\n",
            movie.count,audio.total(),audio.format.nSamplesPerSec,
            crc32(0,canvas.image.data(),(uInt)canvas.image.size()));
        DWORD sample=std::min(72*audio.format.nSamplesPerSec,audio.total()-1);
        audio.play(sample,true);
        require(index()==std::min(movie.count-1,unsigned(uint64_t(sample)*fps/audio.format.nSamplesPerSec)));
        printf("waveout=%d\n",audio.device!=nullptr);
        if (audio.device && audio.total()>audio.format.nSamplesPerSec && movie.count>fps) {
            // 只提交静音样本检查设备时钟，不改变音量。
            audio.clear();
            memset(audio.pcm.data(),0,audio.pcm.size());
            audio.play(0,false);
            Sleep(600);
            unsigned now=index();
            printf("frame_after_600ms=%u\n",now);
            require(now>10 && now<80);
            audio.toggle();
            Sleep(60);
            require(index()<=now+4);
        }
    }
};

int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,LPWSTR cmd,int) {
    SetProcessDPIAware();
    bool test=wcscmp(cmd,L"--verify")==0;
    HRESULT result=S_OK;
    try {
        check(CoInitializeEx(nullptr,COINIT_MULTITHREADED));
        check(MFStartup(MF_VERSION));
        App app;
        app.audio.decode();
        if (test) app.verify();
        app.run(instance,test);
    } catch (HRESULT error) { result=error; }
      catch (...) { result=E_FAIL; }
    MFShutdown();
    CoUninitialize();
    if (FAILED(result)) {
        wchar_t text[200];
        swprintf(text,200,L"无法播放。请检查文件是否完整，以及 Windows 媒体功能是否可用。 (0x%08lX)",(DWORD)result);
        if (test) printf("error=0x%08lx\n",(DWORD)result);
        else MessageBoxW(nullptr,text,L"初见",MB_ICONERROR);
        return 1;
    }
    return 0;
}
