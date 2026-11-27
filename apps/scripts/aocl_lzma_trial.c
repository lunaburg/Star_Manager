/* Test-only ABI adapter. Build against the exact AOCL headers used by the DLL. */
#include <stdlib.h>
#include "aoclAlgoOpt.h"
#include "algos/lzma/LzmaEnc.h"

#if defined(AOCL_ENABLE_THREADS) || !defined(_7ZIP_ST)
#error This experiment requires both AOCL and native internal threading disabled
#endif
#ifndef AOCL_LZMA_OPT
#error This experiment requires AOCL optimized code enabled
#endif

static void *trial_alloc(ISzAllocPtr p, size_t size) { (void)p; return malloc(size); }
static void trial_free(ISzAllocPtr p, void *ptr) { (void)p; free(ptr); }
static const ISzAlloc allocator = { trial_alloc, trial_free };

__declspec(dllexport) int trial_encode(const unsigned char *src, size_t src_len,
                                     unsigned char *dest, size_t *dest_len)
{
    CLzmaEncProps props;
    SizeT props_len = 5, encoded_len;
    SRes result;
    if (!dest_len || *dest_len < 5) return SZ_ERROR_PARAM;
    LzmaEncProps_Init(&props);
    props.level = 5;
    props.dictSize = 131072;
    props.lc = 3; props.lp = 0; props.pb = 2;
    props.algo = 1; props.fb = 123; props.btMode = 1;
    props.numHashBytes = 4; props.mc = 77;
    props.writeEndMark = 1; props.numThreads = 1;
    props.cacheEfficientStrategy = 0;
    encoded_len = *dest_len - 5;
    result = LzmaEncode(dest + 5, &encoded_len, src, src_len, &props,
                        dest, &props_len, 1, NULL, &allocator, &allocator);
    *dest_len = encoded_len + props_len;
    return result;
}
