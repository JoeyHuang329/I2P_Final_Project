#define UNICODE
#define _UNICODE
#include <windows.h>
#include <wchar.h>
#include <commctrl.h>

static int fail(LPCWSTR text) {
    MessageBoxW(NULL,text,L"Bodyweight Coach V3",MB_OK | MB_ICONERROR);
    return 1;
}
int WINAPI WinMain(HINSTANCE inst,HINSTANCE prev,LPSTR args,int show) {
    wchar_t root[1024],exe[1200],cmd[2500];
    DWORD len=GetModuleFileNameW(NULL,root,1024);
    if (!len || len>=1024 || !wcsrchr(root,L'\\')) return fail(L"Cannot locate Coach.");
    *wcsrchr(root,L'\\')=0;
    BOOL test = !lstrcmpA(args,"--smoke-test");
    HANDLE mutex=CreateMutexW(NULL,FALSE,L"Local\\NTHUBodyweightCoachV3");
    if (mutex && GetLastError()==ERROR_ALREADY_EXISTS) {
        HWND old=FindWindowW(NULL,L"Bodyweight Coach V3");
        if (old) {ShowWindow(old,SW_RESTORE); SetForegroundWindow(old);}
        else MessageBoxW(NULL,L"Coach is already starting.",L"Bodyweight Coach V3",MB_OK);
        return 0;
    }
    swprintf(exe,1200,L"%ls\\runtime\\pythonw.exe",root);
    swprintf(cmd,2500,L"\"%ls\" -I -B \"%ls\\packaging\\desktop_entry.py\" %ls",exe,root,test?L"--smoke-test":L"");
    STARTUPINFOW si={0}; si.cb=sizeof(si);
    PROCESS_INFORMATION pi={0};
    if (!CreateProcessW(exe,cmd,NULL,NULL,FALSE,0,NULL,root,&si,&pi))
        return fail(L"Coach could not start its runtime. Please reinstall the complete app.");
    CloseHandle(pi.hThread);
    if (!test) {
        SetProcessDPIAware();
        INITCOMMONCONTROLSEX cc={sizeof(cc),ICC_PROGRESS_CLASS};
        InitCommonControlsEx(&cc);
        int x=(GetSystemMetrics(SM_CXSCREEN)-420)/2,y=(GetSystemMetrics(SM_CYSCREEN)-156)/2;
        HWND splash=CreateWindowExW(WS_EX_TOOLWINDOW,L"STATIC",NULL,WS_POPUP|WS_BORDER|WS_VISIBLE,x,y,420,156,NULL,NULL,inst,NULL);
        HWND text=CreateWindowW(L"STATIC",L"Bodyweight Coach   /   V3",WS_VISIBLE|WS_CHILD,30,22,365,38,splash,NULL,inst,NULL);
        HFONT font=CreateFontW(-26,0,0,0,700,0,0,0,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");
        SendMessageW(text,WM_SETFONT,(WPARAM)font,TRUE);
        HWND caption=CreateWindowW(L"STATIC",L"Loading exercises and camera controls...",WS_VISIBLE|WS_CHILD,31,70,365,26,splash,NULL,inst,NULL);
        SendMessageW(caption,WM_SETFONT,(WPARAM)GetStockObject(DEFAULT_GUI_FONT),TRUE);
        HWND bar=CreateWindowW(PROGRESS_CLASSW,NULL,WS_VISIBLE|WS_CHILD|PBS_MARQUEE,30,110,360,11,splash,NULL,inst,NULL);
        SendMessageW(bar,PBM_SETMARQUEE,TRUE,25);
        MSG msg;
        DWORD start=GetTickCount();
        while (GetTickCount()-start<45000 && WaitForSingleObject(pi.hProcess,60)==WAIT_TIMEOUT) {
            while(PeekMessageW(&msg,NULL,0,0,PM_REMOVE)){TranslateMessage(&msg);DispatchMessageW(&msg);}
            if(FindWindowW(NULL,L"Bodyweight Coach V3") || FindWindowW(NULL,L"Coach startup error"))break;
        }
        DestroyWindow(splash);DeleteObject(font);
    }
    WaitForSingleObject(pi.hProcess,INFINITE);
    DWORD code=1;
    GetExitCodeProcess(pi.hProcess,&code);CloseHandle(pi.hProcess);
    if(code && !test)return fail(L"Coach stopped unexpectedly. Check %LOCALAPPDATA%\\BodyweightCoach\\coach-startup-error.log and make sure Microsoft Edge WebView2 Runtime is installed.");
    return (int)code;
}
