/*
 * TeslaKeychainFix.dylib  —  轻松签「添加注入 -> Dylib 文件」专用
 *
 * 问题：Tesla TMClientNative/KeychainItem 把登录 token 与手机钥匙 RSA 密钥存到
 *   <AppPrefix>.<BundleID>.SharedKeychainAccess
 * 共享钥匙串组。免费个人证书签名时该组不在 keychain-access-groups 授权里，
 * SecItem* 返回 errSecMissingEntitlement(-34018)，于是：
 *   - 登录 token 存不进 -> 每次冷启动重新登录
 *   - 手机钥匙密钥存不进 -> 手机钥匙设置不了
 *
 * 做法：hook SecItemAdd / SecItemCopyMatching / SecItemUpdate / SecItemDelete，
 * 把参数字典里的 kSecAttrAccessGroup ("agrp") 键删掉，Security.framework 会回退到
 * 默认钥匙串组（application-identifier），任何签名都有该组。
 * 不需要改 entitlements、不需要知道 Team ID、不需要越狱。
 *
 * 主程序使用 dyld chained fixups（没有 __la_symbol_ptr），所以不走 fishhook，
 * 而是在 constructor 里改写 __DATA_CONST,__got 中已绑定的指针（只改数据页，COW 允许）。
 * 槽位偏移由 dyld_info -fixups 静态解析得到，重签名不会改变 VM 布局。
 */
#include <stdint.h>
#include <stddef.h>
#include <dlfcn.h>
#include <unistd.h>
#include <mach-o/dyld.h>
#include <mach/mach.h>

typedef int32_t  OSStatus;
typedef const void *CFTypeRef;
typedef const struct __CFString *CFStringRef;
typedef const struct __CFDictionary *CFDictionaryRef;
typedef struct __CFDictionary *CFMutableDictionaryRef;
typedef long CFIndex;

extern CFTypeRef CFDictionaryGetValue(CFDictionaryRef d, const void *key);
extern CFMutableDictionaryRef CFDictionaryCreateMutableCopy(void *alloc, CFIndex cap, CFDictionaryRef d);
extern void CFDictionaryRemoveValue(CFMutableDictionaryRef d, const void *key);
extern void CFRelease(CFTypeRef cf);

#define CFSTR(s) ((CFStringRef)__builtin___CFStringMakeConstantString("" s ""))

static const void *access_group_key(void) {
    static const void *key = NULL;
    if (key == NULL) {
        void *sym = dlsym(RTLD_DEFAULT, "kSecAttrAccessGroup");
        if (sym != NULL) key = *(void * const *)sym;
        if (key == NULL) key = (const void *)CFSTR("agrp");
    }
    return key;
}

extern OSStatus SecItemAdd(CFDictionaryRef attributes, CFTypeRef *result);
extern OSStatus SecItemCopyMatching(CFDictionaryRef query, CFTypeRef *result);
extern OSStatus SecItemUpdate(CFDictionaryRef query, CFDictionaryRef attributesToUpdate);
extern OSStatus SecItemDelete(CFDictionaryRef query);

static CFDictionaryRef without_access_group(CFDictionaryRef d, CFMutableDictionaryRef *out) {
    *out = NULL;
    if (d == NULL) return NULL;
    const void *key = access_group_key();
    if (CFDictionaryGetValue(d, key) == NULL) return d;
    CFMutableDictionaryRef m = CFDictionaryCreateMutableCopy(NULL, 0, d);
    if (m == NULL) return d;
    CFDictionaryRemoveValue(m, key);
    *out = m;
    return (CFDictionaryRef)m;
}

static OSStatus (*orig_add)(CFDictionaryRef, CFTypeRef *);
static OSStatus (*orig_copy)(CFDictionaryRef, CFTypeRef *);
static OSStatus (*orig_update)(CFDictionaryRef, CFDictionaryRef);
static OSStatus (*orig_delete)(CFDictionaryRef);

static OSStatus my_add(CFDictionaryRef attrs, CFTypeRef *result) {
    CFMutableDictionaryRef tmp = NULL;
    CFDictionaryRef a = without_access_group(attrs, &tmp);
    OSStatus r = orig_add ? orig_add(a, result) : -34018;
    if (tmp) CFRelease((CFTypeRef)tmp);
    return r;
}
static OSStatus my_copy(CFDictionaryRef query, CFTypeRef *result) {
    CFMutableDictionaryRef tmp = NULL;
    CFDictionaryRef q = without_access_group(query, &tmp);
    OSStatus r = orig_copy ? orig_copy(q, result) : -34018;
    if (tmp) CFRelease((CFTypeRef)tmp);
    return r;
}
static OSStatus my_update(CFDictionaryRef query, CFDictionaryRef attrs) {
    CFMutableDictionaryRef t1 = NULL, t2 = NULL;
    CFDictionaryRef q = without_access_group(query, &t1);
    CFDictionaryRef a = without_access_group(attrs, &t2);
    OSStatus r = orig_update ? orig_update(q, a) : -34018;
    if (t1) CFRelease((CFTypeRef)t1);
    if (t2) CFRelease((CFTypeRef)t2);
    return r;
}
static OSStatus my_delete(CFDictionaryRef query) {
    CFMutableDictionaryRef tmp = NULL;
    CFDictionaryRef q = without_access_group(query, &tmp);
    OSStatus r = orig_delete ? orig_delete(q) : -34018;
    if (tmp) CFRelease((CFTypeRef)tmp);
    return r;
}

/* __DATA_CONST,__got 中 4 个 bind 相对 Mach-O 头的偏移（dyld_info -fixups） */
#define SLOT_ADD    0x3b7a808   /* _SecItemAdd           @0x103B7A808 */
#define SLOT_COPY   0x3b7a810   /* _SecItemCopyMatching  @0x103B7A810 */
#define SLOT_DELETE 0x3b7a818   /* _SecItemDelete        @0x103B7A818 */
#define SLOT_UPDATE 0x3b7a820   /* _SecItemUpdate        @0x103B7A820 */

static void patch_got(uintptr_t off, void *replacement, void **orig_store) {
    const struct mach_header_64 *hdr =
        (const struct mach_header_64 *)_dyld_get_image_header(0);
    if (hdr == NULL || hdr->magic != MH_MAGIC_64 || hdr->filetype != MH_EXECUTE) return;
    uintptr_t addr = (uintptr_t)hdr + off;
    long ps = getpagesize();
    uintptr_t page = addr & ~(uintptr_t)(ps - 1);
    vm_protect(mach_task_self(), (vm_address_t)page, (vm_size_t)ps, 0,
               VM_PROT_READ | VM_PROT_WRITE | VM_PROT_COPY);
    *orig_store = *(void **)addr;
    *(void **)addr = replacement;
    vm_protect(mach_task_self(), (vm_address_t)page, (vm_size_t)ps, 0,
               VM_PROT_READ | VM_PROT_WRITE);
}

__attribute__((constructor)) static void install_hook(void) {
    patch_got(SLOT_ADD,    (void *)my_add,    (void **)&orig_add);
    patch_got(SLOT_COPY,   (void *)my_copy,   (void **)&orig_copy);
    patch_got(SLOT_DELETE, (void *)my_delete, (void **)&orig_delete);
    patch_got(SLOT_UPDATE, (void *)my_update, (void **)&orig_update);
}
