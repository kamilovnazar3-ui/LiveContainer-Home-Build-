#!/usr/bin/env python3
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-memory-monitor.py <LiveContainer source directory>")

root = Path(sys.argv[1]).resolve()


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count} in {path}")
    path.write_text(source.replace(old, new, 1))
    print(f"Patched {label}: {path.relative_to(root)}")


# A guest app runs inside LiveProcess.appex. Measure the actual guest process,
# not the UI host, and forward compact telemetry over the existing authenticated XPC channel.
live_plugin = root / "LiveProcess/LivePlugIn.m"
replace_once(
    live_plugin,
    '#import <mach-o/dyld.h>\n',
    '#import <mach-o/dyld.h>\n#import <mach/mach.h>\n#import <mach/task_info.h>\n#import <os/proc.h>\n',
    "memory telemetry APIs"
)
replace_once(
    live_plugin,
    '''@implementation LivePlugInHandler
static NSDictionary *retrievedAppInfo;
static xpc_connection_t hostConnection;
''',
    '''static NSDictionary *retrievedAppInfo;
static xpc_connection_t hostConnection;
static dispatch_source_t memoryMonitor;

static void LCReportMemorySnapshot(void) {
    xpc_connection_t connection = hostConnection;
    if (!connection) return;
    uint64_t available = os_proc_available_memory();
    uint64_t footprint = 0;
    task_vm_info_data_t vmInfo = {0};
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    kern_return_t status = task_info(mach_task_self(), TASK_VM_INFO,
                                     (task_info_t)&vmInfo, &count);
    if (status == KERN_SUCCESS) footprint = vmInfo.phys_footprint;
    xpc_object_t message = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_int64(message, "cmd", LCLivePlugInCommandMemoryStats);
    xpc_dictionary_set_int64(message, "pid", getpid());
    xpc_dictionary_set_uint64(message, "available", available);
    xpc_dictionary_set_uint64(message, "footprint", footprint);
    xpc_dictionary_set_bool(message, "footprint_valid", status == KERN_SUCCESS);
    xpc_dictionary_set_double(message, "sample_time", NSDate.date.timeIntervalSince1970);
    xpc_connection_send_message(connection, message);
    xpc_release(message);
}

static void LCStartMemoryMonitor(void) {
    if (memoryMonitor) return;
    memoryMonitor = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0,
                                            dispatch_get_global_queue(QOS_CLASS_UTILITY, 0));
    if (!memoryMonitor) return;
    dispatch_source_set_timer(memoryMonitor,
                              dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_SEC),
                              10 * NSEC_PER_SEC,
                              NSEC_PER_SEC);
    dispatch_source_set_event_handler(memoryMonitor, ^{
        @autoreleasepool { LCReportMemorySnapshot(); }
    });
    dispatch_resume(memoryMonitor);
}

@implementation LivePlugInHandler
''',
    "file-scope memory telemetry sampler"
)
replace_once(
    live_plugin,
    '    retrievedAppInfo = configuration;\n    return nil;\n',
    '    retrievedAppInfo = configuration;\n    LCStartMemoryMonitor();\n    return nil;\n',
    "start guest memory telemetry after authenticated XPC setup"
)

server_header = root / "LiveContainer/LivePlugInSupport/LivePlugInServer.h"
replace_once(
    server_header,
    '    LCLivePlugInCommandConnect = 3,\n',
    '    LCLivePlugInCommandConnect = 3,\n    LCLivePlugInCommandMemoryStats = 4,\n',
    "memory telemetry XPC command"
)

server = root / "LiveContainer/LivePlugInSupport/LivePlugInServer.m"
replace_once(
    server,
    '''                } else if (command == LCLivePlugInCommandError && process.connection == peer) {
                    const char *message = xpc_dictionary_get_string(event, "error");
                    xpc_object_t reply = xpc_dictionary_create_reply(event);
                    if (reply) xpc_connection_send_message(peer, reply);
                    [process failWithError:LCProcessError(message ? @(message) : @"LivePlugIn failed to launch")];
                } else {
''',
    '''                } else if (command == LCLivePlugInCommandError && process.connection == peer) {
                    const char *message = xpc_dictionary_get_string(event, "error");
                    xpc_object_t reply = xpc_dictionary_create_reply(event);
                    if (reply) xpc_connection_send_message(peer, reply);
                    [process failWithError:LCProcessError(message ? @(message) : @"LivePlugIn failed to launch")];
                } else if (command == LCLivePlugInCommandMemoryStats && process.connection == peer) {
                    uint64_t available = xpc_dictionary_get_uint64(event, "available");
                    uint64_t footprint = xpc_dictionary_get_uint64(event, "footprint");
                    BOOL footprintValid = xpc_dictionary_get_bool(event, "footprint_valid");
                    double sampleTime = xpc_dictionary_get_double(event, "sample_time");
                    NSLog(@"[LCMemory] guest pid=%d available=%.1f MiB footprint=%@%.1f MiB sample=%.0f",
                          pid.intValue,
                          (double)available / 1048576.0,
                          footprintValid ? @"" : @"unavailable/",
                          footprintValid ? (double)footprint / 1048576.0 : 0.0,
                          sampleTime);
                } else {
''',
    "receive authenticated per-guest memory telemetry"
)
