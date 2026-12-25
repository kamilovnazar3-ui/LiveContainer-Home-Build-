#!/usr/bin/env python3
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-memory-donor.py <LiveContainer source directory>")

root = Path(sys.argv[1]).resolve()


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count} in {path}")
    path.write_text(source.replace(old, new, 1))
    print(f"Patched {label}: {path.relative_to(root)}")


# Reuse LiveProcess.appex as a short-lived donor. It is already embedded,
# provisioned and launched by PlugInKit; donor mode bypasses guest-extension loading.
live_plugin = root / "LiveProcess/LivePlugIn.m"
replace_once(
    live_plugin,
    '#import <mach-o/dyld.h>\n',
    '#import <mach-o/dyld.h>\n#import <mach/mach.h>\n#import <mach/memory_object_types.h>\n#import <mach/vm_map.h>\n#import <mach/vm_statistics.h>\n#import <mach/task_info.h>\n#import <os/proc.h>\n#include <stdint.h>\n#include <unistd.h>\n',
    "Mach memory donor APIs"
)
replace_once(
    live_plugin,
    '''@implementation LivePlugInHandler
static NSDictionary *retrievedAppInfo;
static xpc_connection_t hostConnection;
''',
    '''static NSDictionary *retrievedAppInfo;
static xpc_connection_t hostConnection;

#ifndef MAP_MEM_LEDGER_TAGGED
#define MAP_MEM_LEDGER_TAGGED 0x002000
#endif
#ifndef MAP_MEM_NAMED_CREATE
#define MAP_MEM_NAMED_CREATE 0x020000
#endif

static uint64_t LCMemoryDonorWord(uint64_t index, uint64_t seed) {
    uint64_t z = index + seed + UINT64_C(0x9e3779b97f4a7c15);
    z = (z ^ (z >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)) * UINT64_C(0x94d049bb133111eb);
    return z ^ (z >> 31);
}

static int LCMemoryDonorMain(NSDictionary *configuration) {
    const uint64_t bytes = [configuration[@"LCMemoryDonorBytes"] unsignedLongLongValue];
    const uint64_t seed = UINT64_C(0x4c434d454d4f5259);
    if (!hostConnection || !bytes || bytes > (64ULL << 20) || bytes % vm_page_size) {
        NSLog(@"[LCMemory] donor rejected invalid request bytes=%llu", bytes);
        return 2;
    }
    uint64_t availableBefore = os_proc_available_memory();
    if (availableBefore < bytes + (128ULL << 20)) {
        NSLog(@"[LCMemory] donor refused: only %.1f MiB process headroom",
              (double)availableBefore / 1048576.0);
        return 6;
    }

    memory_object_size_t size = bytes;
    mach_port_t entry = MACH_PORT_NULL;
    kern_return_t kr = mach_make_memory_entry_64(
        mach_task_self(), &size, 0,
        MAP_MEM_NAMED_CREATE | MAP_MEM_LEDGER_TAGGED | VM_PROT_READ | VM_PROT_WRITE,
        &entry, MACH_PORT_NULL);
    if (kr != KERN_SUCCESS || size != bytes || !MACH_PORT_VALID(entry)) {
        NSLog(@"[LCMemory] donor create failed kr=%d size=%llu", kr, size);
        if (MACH_PORT_VALID(entry)) mach_port_deallocate(mach_task_self(), entry);
        return 3;
    }

    vm_address_t address = 0;
    kr = vm_map(mach_task_self(), &address, bytes, 0, VM_FLAGS_ANYWHERE, entry, 0,
                FALSE, VM_PROT_READ | VM_PROT_WRITE,
                VM_PROT_READ | VM_PROT_WRITE, VM_INHERIT_NONE);
    if (kr != KERN_SUCCESS) {
        NSLog(@"[LCMemory] donor map-local failed kr=%d", kr);
        mach_port_deallocate(mach_task_self(), entry);
        return 4;
    }

    volatile uint64_t *words = (volatile uint64_t *)(uintptr_t)address;
    for (uint64_t i = 0, count = bytes / sizeof(uint64_t); i < count; ++i) {
        words[i] = LCMemoryDonorWord(i, seed);
    }

    task_vm_info_data_t info = {0};
    mach_msg_type_number_t infoCount = TASK_VM_INFO_COUNT;
    kern_return_t infoStatus = task_info(mach_task_self(), TASK_VM_INFO,
                                         (task_info_t)&info, &infoCount);

    xpc_object_t message = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_int64(message, "cmd", LCLivePlugInCommandMemoryDonorRegion);
    xpc_dictionary_set_uint64(message, "bytes", bytes);
    xpc_dictionary_set_uint64(message, "seed", seed);
    xpc_dictionary_set_uint64(message, "donor_available", os_proc_available_memory());
    xpc_dictionary_set_uint64(message, "donor_footprint",
                              infoStatus == KERN_SUCCESS ? info.phys_footprint : 0);
    xpc_dictionary_set_bool(message, "donor_footprint_valid", infoStatus == KERN_SUCCESS);
    xpc_dictionary_set_mach_send(message, "entry", entry);

    dispatch_semaphore_t completed = dispatch_semaphore_create(0);
    __block BOOL accepted = NO;
    xpc_connection_send_message_with_reply(
        hostConnection, message,
        dispatch_get_global_queue(QOS_CLASS_UTILITY, 0),
        ^(xpc_object_t reply) {
            accepted = reply && xpc_get_type(reply) == XPC_TYPE_DICTIONARY
                && xpc_dictionary_get_bool(reply, "mapped");
            dispatch_semaphore_signal(completed);
        });
    long waitResult = dispatch_semaphore_wait(
        completed, dispatch_time(DISPATCH_TIME_NOW, 15 * NSEC_PER_SEC));

    vm_deallocate(mach_task_self(), address, bytes);
    mach_port_deallocate(mach_task_self(), entry);

    NSLog(@"[LCMemory] donor pid=%d bytes=%llu accepted=%d wait=%ld",
          getpid(), bytes, accepted, waitResult);
    return waitResult == 0 && accepted ? 0 : 5;
}

@implementation LivePlugInHandler
''',
    "donor-mode implementation"
)
replace_once(
    live_plugin,
    '''    NSDictionary *appInfo = LivePlugInHandler.retrievedAppInfo;

    // Install inside the actual guest process: its UIWindow receives the
    // three-finger touch sequence. The Darwin notification relays the request
    // to the single host-side switcher without presenting a second UI here.
    [[LCGuestTripleTapRelay shared] start];

    configError = LCRunGuestExtension(appInfo, argc, argv, envp, apple);
''',
    '''    NSDictionary *appInfo = LivePlugInHandler.retrievedAppInfo;

    if ([appInfo[@"LCMemoryDonor"] boolValue]) {
        return LCMemoryDonorMain(appInfo);
    }

    // Install inside the actual guest process: its UIWindow receives the
    // three-finger touch sequence. The Darwin notification relays the request
    // to the single host-side switcher without presenting a second UI here.
    [[LCGuestTripleTapRelay shared] start];

    configError = LCRunGuestExtension(appInfo, argc, argv, envp, apple);
''',
    "donor-mode entrypoint"
)

server_header = root / "LiveContainer/LivePlugInSupport/LivePlugInServer.h"
replace_once(
    server_header,
    '    LCLivePlugInCommandConnect = 3,\n',
    '    LCLivePlugInCommandConnect = 3,\n    LCLivePlugInCommandMemoryDonorRegion = 4,\n',
    "donor XPC command"
)
replace_once(
    server_header,
    '+ (void)resolvePendingRequests;\n',
    '+ (void)resolvePendingRequests;\n+ (void)startMemoryDonorForGuestProcess;\n',
    "donor manager API"
)

server = root / "LiveContainer/LivePlugInSupport/LivePlugInServer.m"
replace_once(
    server,
    '#import <signal.h>\n',
    '#import <signal.h>\n#import <mach/mach.h>\n#import <mach/task_info.h>\n#import <mach/memory_object_types.h>\n#import <mach/vm_statistics.h>\n#import <os/proc.h>\n#import <unistd.h>\n#import <objc/message.h>\n#import <errno.h>\n',
    "host memory mapping APIs"
)
replace_once(
    server,
    '''@property(nonatomic) BOOL finished;
@end

static NSMutableDictionary<NSUUID *, LCLivePlugIn *> *launches;
''',
    '''@property(nonatomic) BOOL finished;
@property(nonatomic) BOOL memoryDonor;
@end

static NSMutableDictionary<NSUUID *, LCLivePlugIn *> *launches;
static NSMutableArray<NSDictionary *> *memoryDonorMappings;

#ifndef MAP_MEM_LEDGER_TAGGED
#define MAP_MEM_LEDGER_TAGGED 0x002000
#endif
#ifndef MAP_MEM_NAMED_CREATE
#define MAP_MEM_NAMED_CREATE 0x020000
#endif

static uint64_t LCHostMemoryDonorWord(uint64_t index, uint64_t seed) {
    uint64_t z = index + seed + UINT64_C(0x9e3779b97f4a7c15);
    z = (z ^ (z >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)) * UINT64_C(0x94d049bb133111eb);
    return z ^ (z >> 31);
}

static uint64_t LCHostSystemHeadroom(void) {
    vm_statistics64_data_t stats = {0};
    mach_msg_type_number_t count = HOST_VM_INFO64_COUNT;
    kern_return_t kr = host_statistics64(mach_host_self(), HOST_VM_INFO64,
                                         (host_info64_t)&stats, &count);
    if (kr != KERN_SUCCESS) return 0;
    uint64_t page = vm_kernel_page_size;
    return (uint64_t)(stats.free_count + stats.inactive_count +
                      stats.speculative_count + stats.purgeable_count) * page;
}

static void LCHostMemorySnapshot(uint64_t *footprint, uint64_t *available, uint64_t *resident) {
    task_vm_info_data_t info = {0};
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    kern_return_t kr = task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&info, &count);
    if (footprint) *footprint = kr == KERN_SUCCESS ? info.phys_footprint : 0;
    if (resident) *resident = kr == KERN_SUCCESS ? info.resident_size : 0;
    if (available) *available = os_proc_available_memory();
}
''',
    "host donor state and accounting"
)
replace_once(
    server,
    '''        launches = [NSMutableDictionary new];
        pendingConnections = [NSMutableDictionary new];
''',
    '''        launches = [NSMutableDictionary new];
        memoryDonorMappings = [NSMutableArray new];
        pendingConnections = [NSMutableDictionary new];
''',
    "initialize donor mapping registry"
)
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
                } else if (command == LCLivePlugInCommandMemoryDonorRegion &&
                           process.connection == peer && process.memoryDonor) {
                    uint64_t bytes = xpc_dictionary_get_uint64(event, "bytes");
                    uint64_t seed = xpc_dictionary_get_uint64(event, "seed");
                    uint64_t donorAvailable = xpc_dictionary_get_uint64(event, "donor_available");
                    uint64_t donorFootprint = xpc_dictionary_get_uint64(event, "donor_footprint");
                    BOOL donorFootprintValid = xpc_dictionary_get_bool(event, "donor_footprint_valid");
                    mach_port_t entry = xpc_dictionary_copy_mach_send(event, "entry");
                    vm_address_t address = 0;
                    kern_return_t mapStatus = KERN_INVALID_ARGUMENT;
                    BOOL verified = NO;

                    if (MACH_PORT_VALID(entry) && bytes == (64ULL << 20) && bytes % vm_page_size == 0) {
                        mapStatus = vm_map(mach_task_self(), &address, bytes, 0, VM_FLAGS_ANYWHERE,
                                           entry, 0, FALSE, VM_PROT_READ | VM_PROT_WRITE,
                                           VM_PROT_READ | VM_PROT_WRITE, VM_INHERIT_NONE);
                        if (mapStatus == KERN_SUCCESS) {
                            const volatile uint64_t *words = (const volatile uint64_t *)(uintptr_t)address;
                            verified = YES;
                            for (uint64_t i = 0, count = bytes / sizeof(uint64_t); i < count; ++i) {
                                if (words[i] != LCHostMemoryDonorWord(i, seed)) {
                                    verified = NO;
                                    break;
                                }
                            }
                            if (verified) {
                                [memoryDonorMappings addObject:@{
                                    @"address": @(address), @"bytes": @(bytes), @"seed": @(seed)
                                }];
                            } else {
                                vm_deallocate(mach_task_self(), address, bytes);
                                address = 0;
                            }
                        }
                    }
                    if (MACH_PORT_VALID(entry)) mach_port_deallocate(mach_task_self(), entry);

                    uint64_t hostFootprint = 0, hostAvailable = 0, hostResident = 0;
                    LCHostMemorySnapshot(&hostFootprint, &hostAvailable, &hostResident);
                    xpc_object_t reply = xpc_dictionary_create_reply(event);
                    if (reply) {
                        xpc_dictionary_set_bool(reply, "mapped", verified);
                        xpc_dictionary_set_int64(reply, "map_status", mapStatus);
                        xpc_connection_send_message(peer, reply);
                    }
                    NSLog(@"[LCMemory] donor pid=%d mapped=%d bytes=%llu map_kr=%d "
                          "donor_fp=%.1f donor_avail=%.1f host_fp=%.1f host_avail=%.1f host_rss=%.1f",
                          pid.intValue, verified, bytes, mapStatus,
                          donorFootprintValid ? (double)donorFootprint / 1048576.0 : -1.0,
                          (double)donorAvailable / 1048576.0,
                          (double)hostFootprint / 1048576.0,
                          (double)hostAvailable / 1048576.0,
                          (double)hostResident / 1048576.0);

                    if (verified) {
                        pid_t donorPID = pid.intValue;
                        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC),
                                       dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
                            const volatile uint64_t *words = (const volatile uint64_t *)(uintptr_t)address;
                            BOOL retained = YES;
                            for (uint64_t i = 0, count = bytes / sizeof(uint64_t); i < count; ++i) {
                                if (words[i] != LCHostMemoryDonorWord(i, seed)) {
                                    retained = NO;
                                    break;
                                }
                            }
                            uint64_t fp = 0, avail = 0, rss = 0;
                            LCHostMemorySnapshot(&fp, &avail, &rss);
                            int alive = kill(donorPID, 0) == 0 || errno != ESRCH;
                            NSLog(@"[LCMemory] donor_after_5s pid=%d gone=%d retained=%d "
                                  "host_fp=%.1f host_avail=%.1f host_rss=%.1f",
                                  donorPID, !alive, retained,
                                  (double)fp / 1048576.0,
                                  (double)avail / 1048576.0,
                                  (double)rss / 1048576.0);
                        });
                    }
                } else {
''',
    "map and verify donor-owned RAM in the guest process"
)
replace_once(
    server,
    '''- (instancetype)initWithUUID:(NSUUID*)identifier configuration:(NSDictionary *)configuration {
    _identifier = identifier;
''',
    '''- (instancetype)initWithUUID:(NSUUID*)identifier configuration:(NSDictionary *)configuration {
    _identifier = identifier;
    _memoryDonor = [configuration[@"LCMemoryDonor"] boolValue];
''',
    "identify donor instances"
)
replace_once(
    server,
    '''+ (void)resolvePendingRequests {
''',
    '''+ (void)startMemoryDonorForGuestProcess {
    static BOOL started = NO;
    static BOOL starting = NO;
    @synchronized(self) {
        if (started || starting) return;
        starting = YES;
    }
    uint64_t systemHeadroom = LCHostSystemHeadroom();
    if (systemHeadroom < (512ULL << 20)) {
        @synchronized(self) { starting = NO; }
        NSLog(@"[LCMemory] donor skipped: system headroom %.1f MiB is below 512 MiB",
              (double)systemHeadroom / 1048576.0);
        return;
    }

    [self startServer];
    if (listenerError) {
        @synchronized(self) { starting = NO; }
        NSLog(@"[LCMemory] donor server unavailable: %@", listenerError.localizedDescription);
        return;
    }

    NSURL *pluginURL = [[NSUserDefaults lcMainBundle].builtInPlugInsURL
                        URLByAppendingPathComponent:@"LiveProcess.appex" isDirectory:YES];
    NSBundle *pluginBundle = [NSBundle bundleWithURL:pluginURL];
    NSString *identifier = pluginBundle.bundleIdentifier;
    if (!identifier.length) {
        @synchronized(self) { starting = NO; }
        NSLog(@"[LCMemory] LiveProcess.appex bundle identifier unavailable");
        return;
    }

    dlopen("/System/Library/Frameworks/ExtensionFoundation.framework/ExtensionFoundation", RTLD_LAZY | RTLD_GLOBAL);
    Class pkHostClass = NSClassFromString(@"PKHost");
    id host = pkHostClass ? ((id (*)(id, SEL))objc_msgSend)(pkHostClass, sel_registerName("defaultHost")) : nil;
    if (!host) {
        @synchronized(self) { starting = NO; }
        NSLog(@"[LCMemory] PKHost is unavailable");
        return;
    }
    [host discoverPlugInsForAttributes:@{@"NSExtensionIdentifier": identifier}
                                 flags:0
                                 found:^(NSSet<PKHostPlugIn *> *plugins, NSError *error) {
        if (error || plugins.count == 0) {
            @synchronized(self) { starting = NO; }
            NSLog(@"[LCMemory] donor discovery failed: %@", error.localizedDescription);
            return;
        }
        PKHostPlugIn *descriptor = plugins.anyObject;
        NSUUID *uuid = [NSUUID UUID];
        PKHostPlugIn *instance = [descriptor createInstanceWithUUID:uuid];
        if (!instance) {
            @synchronized(self) { starting = NO; }
            NSLog(@"[LCMemory] donor instance creation failed");
            return;
        }

        NSDictionary *configuration = @{
            @"LCMemoryDonor": @YES,
            @"LCMemoryDonorBytes": @(64ULL << 20)
        };
        LCLivePlugIn *donor = [[LCLivePlugIn alloc] initWithUUID:uuid configuration:configuration];
        [host readyPlugIns:@[instance] synchronously:YES environment:@{} languages:@[]
                    persona:nil sandbox:nil
                      ready:^(NSError *readyError, NSArray<NSNumber *> *pids, NSArray<NSUUID *> *uuids) {
            if (readyError || pids.count == 0) {
                @synchronized(self) { starting = NO; }
                NSLog(@"[LCMemory] donor launch failed: %@", readyError.localizedDescription);
                return;
            }
            donor.pid = pids.firstObject.intValue;
            @synchronized(self) {
                started = YES;
                starting = NO;
            }
            [self resolvePendingRequests];
            NSLog(@"[LCMemory] donor launched pid=%d", donor.pid);
        }];
    }];
}

+ (void)resolvePendingRequests {
''',
    "launch short-lived LiveProcess memory donor"
)

lcbootstrap = root / "LiveContainer/LCBootstrap.m"
replace_once(
    lcbootstrap,
    '#import "utils.h"\n',
    '#import "utils.h"\n#import "LivePlugInSupport/LivePlugInServer.h"\n',
    "bootstrap donor manager import"
)
# SAFETY: Do not start the experimental memory donor automatically during guest
# bootstrap. The PKHost launch and cross-process Mach mapping path is disabled
# until it can be validated independently; normal guest launch remains untouched.
print("Memory donor automatic launch disabled for runtime stability.")
