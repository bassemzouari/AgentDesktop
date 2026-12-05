"""Launch a trusted executable on a private Windows desktop."""
import argparse
import ctypes as C
from ctypes import wintypes as W
from contextlib import ExitStack
import math
import os
import shutil
import subprocess
import sys
import time
import uuid

__version__ = "0.1.0rc2"

def positive_timeout(value):
    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timeout must be a positive finite number") from exc
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("timeout must be a positive finite number")
    return seconds

def resolve_executable(value):
    program = shutil.which(value)
    if not program:
        raise FileNotFoundError(f"executable not found: {value}")
    program = os.path.abspath(program)
    if os.path.splitext(program)[1].lower() != ".exe":
        raise ValueError("start an .exe directly; batch files, scripts and shell links are unsupported")
    # Reject known packaged-app aliases. This is not a security boundary.
    if getattr(os.lstat(program),"st_reparse_tag",0)==0x8000001B:
        raise ValueError("packaged-app execution aliases are unsupported")
    return program

class STARTUPINFO(C.Structure):
    _fields_ = [
        ("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR),
        ("lpTitle", W.LPWSTR), ("dwX", W.DWORD), ("dwY", W.DWORD),
        ("dwXSize", W.DWORD), ("dwYSize", W.DWORD), ("dwXCountChars", W.DWORD),
        ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD),
        ("dwFlags", W.DWORD), ("wShowWindow", W.WORD), ("cbReserved2", W.WORD),
        ("lpReserved2", C.c_void_p), ("hStdInput", W.HANDLE),
        ("hStdOutput", W.HANDLE), ("hStdError", W.HANDLE),
    ]

class STARTUPINFOEX(C.Structure):
    _fields_ = [("StartupInfo", STARTUPINFO), ("lpAttributeList", C.c_void_p)]

class PROCESS_INFORMATION(C.Structure):
    _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE),
                ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]

class BASIC_LIMITS(C.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", C.c_int64), ("PerJobUserTimeLimit", C.c_int64),
        ("LimitFlags", W.DWORD), ("MinimumWorkingSetSize", C.c_size_t),
        ("MaximumWorkingSetSize", C.c_size_t), ("ActiveProcessLimit", W.DWORD),
        ("Affinity", C.c_size_t), ("PriorityClass", W.DWORD), ("SchedulingClass", W.DWORD),
    ]

class EXTENDED_LIMITS(C.Structure):
    _fields_ = [("BasicLimitInformation", BASIC_LIMITS), ("IoInfo", C.c_uint64 * 6),
                ("ProcessMemoryLimit", C.c_size_t), ("JobMemoryLimit", C.c_size_t),
                ("PeakProcessMemoryUsed", C.c_size_t), ("PeakJobMemoryUsed", C.c_size_t)]

class BASIC_ACCOUNTING(C.Structure):
    _fields_ = [
        ("TotalUserTime", C.c_int64), ("TotalKernelTime", C.c_int64),
        ("ThisPeriodTotalUserTime", C.c_int64), ("ThisPeriodTotalKernelTime", C.c_int64),
        ("TotalPageFaultCount", W.DWORD), ("TotalProcesses", W.DWORD),
        ("ActiveProcesses", W.DWORD), ("TotalTerminatedProcesses", W.DWORD),
    ]

INVALID_HANDLE = C.c_void_p(-1).value

class Windows:
    """Win32 bindings owned by the single-threaded CLI, not an embeddable API."""
    def __init__(self):
        u = C.WinDLL("user32", use_last_error=True)
        k = C.WinDLL("kernel32", use_last_error=True)
        p = C.c_void_p
        size = C.c_size_t
        for dll, name, result, args in [
            (u,"CreateWindowStationW",W.HANDLE,[W.LPCWSTR,W.DWORD,W.DWORD,p]),
            (u,"CloseWindowStation",W.BOOL,[W.HANDLE]),
            (u,"GetProcessWindowStation",W.HANDLE,[]),
            (u,"SetProcessWindowStation",W.BOOL,[W.HANDLE]),
            (u,"CreateDesktopExW",W.HANDLE,[W.LPCWSTR,W.LPCWSTR,p,W.DWORD,W.DWORD,p,W.ULONG,p]),
            (u,"CloseDesktop",W.BOOL,[W.HANDLE]),
            (u,"GetUserObjectInformationW",W.BOOL,[W.HANDLE,C.c_int,p,W.DWORD,C.POINTER(W.DWORD)]),
            (k,"CreateJobObjectW",W.HANDLE,[p,W.LPCWSTR]),
            (k,"SetInformationJobObject",W.BOOL,[W.HANDLE,C.c_int,p,W.DWORD]),
            (k,"QueryInformationJobObject",W.BOOL,[W.HANDLE,C.c_int,p,W.DWORD,C.POINTER(W.DWORD)]),
            (k,"TerminateJobObject",W.BOOL,[W.HANDLE,W.UINT]),
            (k,"CloseHandle",W.BOOL,[W.HANDLE]),
            (k,"GetCurrentProcess",W.HANDLE,[]),
            (k,"GetStdHandle",W.HANDLE,[W.DWORD]),
            (k,"GetConsoleMode",W.BOOL,[W.HANDLE,C.POINTER(W.DWORD)]),
            (k,"CreateFileW",W.HANDLE,[W.LPCWSTR,W.DWORD,W.DWORD,p,W.DWORD,W.DWORD,W.HANDLE]),
            (k,"DuplicateHandle",W.BOOL,[W.HANDLE,W.HANDLE,W.HANDLE,C.POINTER(W.HANDLE),W.DWORD,W.BOOL,W.DWORD]),
            (k,"InitializeProcThreadAttributeList",W.BOOL,[p,W.DWORD,W.DWORD,C.POINTER(size)]),
            (k,"UpdateProcThreadAttribute",W.BOOL,[p,W.DWORD,size,p,size,p,p]),
            (k,"DeleteProcThreadAttributeList",None,[p]),
            (k,"CreateProcessW",W.BOOL,[W.LPCWSTR,W.LPWSTR,p,p,W.BOOL,W.DWORD,p,W.LPCWSTR,C.POINTER(STARTUPINFO),C.POINTER(PROCESS_INFORMATION)]),
            (k,"ResumeThread",W.DWORD,[W.HANDLE]),
            (k,"WaitForSingleObject",W.DWORD,[W.HANDLE,W.DWORD]),
            (k,"GetExitCodeProcess",W.BOOL,[W.HANDLE,C.POINTER(W.DWORD)]),
        ]:
            f=getattr(dll,name)
            f.restype,f.argtypes=result,args
            setattr(self,name,f)

def check(value, operation):
    if not value:
        error=C.get_last_error()
        raise OSError(error, f"{operation}: {C.FormatError(error).strip()}")
    return value

def valid_handle(handle, operation):
    return check(handle if handle != INVALID_HANDLE else None, operation)

def station_name(api, handle):
    buf=C.create_unicode_buffer(256)
    check(api.GetUserObjectInformationW(handle,2,buf,C.sizeof(buf),None),"GetUserObjectInformationW")
    return buf.value

def desktop_path(api, stack, native):
    original=check(api.GetProcessWindowStation(),"GetProcessWindowStation")
    if native:
        if station_name(api,original).casefold()!="winsta0":
            raise ValueError("native mode requires the interactive window station")
        station=original
    else:
        station=check(api.CreateWindowStationW(None,0,0x37F,None),"CreateWindowStationW")
        stack.callback(api.CloseWindowStation,station)
        if station_name(api,station).casefold()=="winsta0":
            raise ValueError("refusing to use the interactive station for isolated mode")
        check(api.SetProcessWindowStation(station),"SetProcessWindowStation")
    name="AgentDesktop-"+uuid.uuid4().hex[:12]
    try:
        desktop=check(api.CreateDesktopExW(name,None,None,0,0x10000000,None,8192,None),"CreateDesktopExW")
        stack.callback(api.CloseDesktop,desktop)
        return station_name(api,station)+"\\"+name
    finally:
        if not native:
            check(api.SetProcessWindowStation(original),"restore original window station")

def std_handle(api, stack, index, source=None):
    handle=api.GetStdHandle(index & 0xFFFFFFFF) if source is None else source
    if not handle or handle==INVALID_HANDLE:
        access=0x80000000 if index==-10 else 0x40000000
        handle=valid_handle(api.CreateFileW("NUL",access,3,None,3,0x80,None),"open NUL")
        stack.callback(api.CloseHandle,handle)
    elif api.GetConsoleMode(handle,C.byref(W.DWORD())):
        # A detached child cannot reliably use handles belonging to a console.
        raise ValueError("console handles are unsupported; use --log PATH or redirect all standard streams")
    duplicate=W.HANDLE()
    current=api.GetCurrentProcess()
    check(api.DuplicateHandle(current,handle,current,C.byref(duplicate),0,True,2),"DuplicateHandle")
    stack.callback(api.CloseHandle,duplicate.value)
    return duplicate.value

def active_processes(api, job):
    accounting=BASIC_ACCOUNTING()
    check(api.QueryInformationJobObject(job,1,C.byref(accounting),C.sizeof(accounting),None),"QueryInformationJobObject")
    return accounting.ActiveProcesses

def finish_job(api, job, exit_code, cleanup_timeout=5.0):
    # This job is private and created by this invocation. Never target a PID.
    if active_processes(api,job):
        check(api.TerminateJobObject(job,exit_code & 0xFFFFFFFF),"TerminateJobObject")
    deadline=time.monotonic()+cleanup_timeout
    while active_processes(api,job):
        if time.monotonic()>=deadline:
            raise OSError("owned job cleanup could not be confirmed")
        time.sleep(.025)
    return exit_code

def run(argv, native, timeout, log=None):
    if os.name!="nt":
        raise ValueError("AgentDesktop requires Windows 10/11 or Windows Server 2016+")
    if C.sizeof(C.c_void_p)!=8:
        raise ValueError("AgentDesktop requires 64-bit Python")
    program=resolve_executable(argv[0])
    api=Windows()
    with ExitStack() as resources:
        path=desktop_path(api,resources,native)
        job=check(api.CreateJobObjectW(None,None),"CreateJobObjectW")
        # Close the job before the desktop/station. The handle is never inherited.
        resources.callback(api.CloseHandle,job)
        limits=EXTENDED_LIMITS()
        limits.BasicLimitInformation.LimitFlags=0x2000 # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        check(api.SetInformationJobObject(job,9,C.byref(limits),C.sizeof(limits)),"SetInformationJobObject")
        with ExitStack() as launch:
            if log is None:
                sources=(None,None,None)
            else:
                import msvcrt
                log_stream=launch.enter_context(open(log,"xb",buffering=0))
                output=msvcrt.get_osfhandle(log_stream.fileno())
                sources=(0,output,output)
            handles=(W.HANDLE*3)(*(std_handle(api,launch,index,source) for index,source in zip((-10,-11,-12),sources)))
            jobs=(W.HANDLE*1)(job)
            size=C.c_size_t()
            api.InitializeProcThreadAttributeList(None,2,0,C.byref(size))
            if not size.value:
                check(False,"size of process attribute list")
            attrs=C.create_string_buffer(size.value)
            check(api.InitializeProcThreadAttributeList(attrs,2,0,C.byref(size)),"InitializeProcThreadAttributeList")
            launch.callback(api.DeleteProcThreadAttributeList,attrs)
            # PROC_THREAD_ATTRIBUTE_HANDLE_LIST and PROC_THREAD_ATTRIBUTE_JOB_LIST.
            check(api.UpdateProcThreadAttribute(attrs,0,0x20002,handles,C.sizeof(handles),None,None),"handle list")
            check(api.UpdateProcThreadAttribute(attrs,0,0x2000D,jobs,C.sizeof(jobs),None,None),"job list")
            startup=STARTUPINFOEX()
            startup.StartupInfo.cb=C.sizeof(startup)
            startup.StartupInfo.lpDesktop=path
            startup.StartupInfo.dwFlags=0x100 # STARTF_USESTDHANDLES
            startup.StartupInfo.hStdInput,startup.StartupInfo.hStdOutput,startup.StartupInfo.hStdError=handles
            startup.lpAttributeList=C.cast(attrs,C.c_void_p)
            process=PROCESS_INFORMATION()
            command=C.create_unicode_buffer(subprocess.list2cmdline([program,*argv[1:]]))
            # Atomic job assignment during creation removes the pre-assignment orphan window.
            # CREATE_SUSPENDED | CREATE_NO_WINDOW | EXTENDED_STARTUPINFO_PRESENT
            check(api.CreateProcessW(program,command,None,None,True,0x4|0x08000000|0x80000,None,None,C.byref(startup.StartupInfo),C.byref(process)),"CreateProcessW")
            resources.callback(api.CloseHandle,process.hProcess)
            resources.callback(api.CloseHandle,process.hThread)
        try:
            if api.ResumeThread(process.hThread)==0xFFFFFFFF:
                check(False,"ResumeThread")
            deadline=None if timeout is None else time.monotonic()+timeout
            while True:
                remaining=200 if deadline is None else math.ceil(max(0,min(.2,deadline-time.monotonic()))*1000)
                result=api.WaitForSingleObject(process.hProcess,remaining)
                if result==0:
                    code=W.DWORD()
                    check(api.GetExitCodeProcess(process.hProcess,C.byref(code)),"GetExitCodeProcess")
                    status=C.c_int32(code.value).value
                    break
                if result!=0x102:
                    check(False,"WaitForSingleObject")
                if deadline is not None and time.monotonic()>=deadline:
                    print("agent-desktop: deadline expired; terminating owned job",file=sys.stderr)
                    status=124
                    break
        except KeyboardInterrupt:
            status=130
        except Exception:
            # Preserve the initial failure; job-close remains the OS fallback.
            try:
                finish_job(api,job,2)
            except Exception as cleanup_error:
                print(f"agent-desktop: cleanup: {cleanup_error}",file=sys.stderr)
            raise
        return finish_job(api,job,status)

def main(argv=None):
    parser=argparse.ArgumentParser(allow_abbrev=False,description=__doc__,epilog="Not a security sandbox. Run only trusted, task-owned executables. Native mode shares the host clipboard.")
    parser.add_argument("--version",action="version",version=__version__)
    parser.add_argument("--native",action="store_true",help="private desktop in WinSta0; shares host clipboard")
    parser.add_argument("--timeout",type=positive_timeout,help="stop the job after positive finite seconds")
    parser.add_argument("--log",metavar="PATH",help="create a new combined output log; stdin is NUL")
    parser.add_argument("command",nargs=argparse.REMAINDER,metavar="-- program [args...]")
    options=parser.parse_args(argv)
    command=options.command
    if command[:1]==["--"]:command=command[1:]
    if not command:parser.error("no executable given")
    try:
        return run(command,options.native,options.timeout,options.log)
    except Exception as error:
        print(f"agent-desktop: {error}",file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130

if __name__=="__main__":
    sys.exit(main())
