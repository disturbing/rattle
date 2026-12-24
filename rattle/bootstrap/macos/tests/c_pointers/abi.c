// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// The C half of `src/main.rt`. The C compiler decides here how each value is passed.

#include <pthread.h>
#include <sched.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef __int128 i128;

typedef struct { uint8_t a, b, c; } Three;
typedef struct { uint32_t a; uint8_t b; } Five;
typedef struct { uint32_t a, b, c; } Twelve;
typedef struct { uint64_t a, b; } Sixteen;
typedef struct { uint64_t a, b, c; uint32_t d; } Large;
typedef struct { float a, b; } Floats2;
typedef struct { float a, b, c; } Floats3;
typedef struct { double a, b, c, d; } Doubles4;
typedef struct { double a; int32_t b; } Mixed;
typedef struct { i128 a; uint64_t b; } Wide;
typedef struct { i128 a; } OneWide;
typedef int8_t Sign;
typedef int32_t Colour;

// `name` is a function, `get_name` gives a pointer to it, and `call_name` compares it with another.
#define CASE(R, name, PARAMS, ARGS, SAME, BODY)              \
    R name PARAMS { BODY }                                   \
    R (*get_##name(void)) PARAMS { return name; }            \
    bool call_##name(R (*f) PARAMS) {                        \
        R a = f ARGS;                                        \
        R b = name ARGS;                                     \
        return SAME;                                         \
    }

CASE(uint64_t, words,
     (uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f, uint64_t g, uint64_t h,
      uint64_t i, uint64_t j),
     (1, 2, 3, 4, 5, 6, 7, 8, 9, 10), a == b,
     return a + 3 * b + 5 * c + 7 * d + 11 * e + 13 * f + 17 * g + 19 * h + 23 * i + 29 * j;)

// Apple's ABI packs the last eight. Each is wider than its type if it isn't extended as C expects.
CASE(int64_t, narrow,
     (int8_t a, uint8_t b, int16_t c, uint16_t d, int32_t e, uint32_t f, bool g, int64_t h, int8_t i,
      uint8_t j, int16_t k, bool l, int32_t m, uint16_t n, int8_t o, uint64_t p),
     (-1, 255, -2, 65535, -3, 4000000000u, true, -4, -5, 254, -6, true, -7, 65534, -8, 9), a == b,
     return a + 3 * (int64_t)b + 5 * (int64_t)c + 7 * (int64_t)d + 11 * (int64_t)e + 13 * (int64_t)f
         + 17 * (int64_t)g + 19 * h + 23 * (int64_t)i + 29 * (int64_t)j + 31 * (int64_t)k
         + 37 * (int64_t)l + 41 * (int64_t)m + 43 * (int64_t)n + 47 * (int64_t)o + 53 * (int64_t)p;)

CASE(double, floats,
     (float a, double b, float c, double d, float e, double f, float g, double h, float i, double j, float k,
      float l),
     (1.5f, 2.5, 3.5f, 4.5, 5.5f, 6.5, 7.5f, 8.5, 9.5f, 10.5, 11.5f, 12.5f), a == b,
     return a + 3 * b + 5 * c + 7 * d + 11 * e + 13 * f + 17 * g + 19 * h + 23 * i + 29 * j + 31 * k
         + 37 * l;)

CASE(float, one_float, (float a), (2.25f), a == b, return a * 2;)
CASE(int8_t, signed_byte, (int32_t a), (-5), a == b && (int64_t)a == -10, return (int8_t)(a * 2);)
CASE(uint8_t, byte, (int32_t a), (-5), a == b && (int64_t)a == 246, return (uint8_t)(a * 2);)
CASE(int16_t, signed_short, (int32_t a), (-500), a == b && (int64_t)a == -1000, return (int16_t)(a * 2);)
CASE(uint16_t, unsigned_short, (int32_t a), (-5), a == b && (int64_t)a == 65526, return (uint16_t)(a * 2);)
CASE(uint32_t, unsigned_int, (int32_t a), (-5), a == b && (uint64_t)a == 4294967286u, return (uint32_t)a * 2;)
CASE(bool, is_odd, (uint64_t a), (7), a == b && a, return a & 1;)

CASE(Three, three, (Three x, uint8_t y), ((Three){1, 2, 3}, 4), a.a == b.a && a.b == b.b && a.c == b.c,
     return ((Three){x.c, x.a, (uint8_t)(x.b + y)});)
CASE(Five, five, (Five x, uint64_t y), ((Five){1000, 2}, 4), a.a == b.a && a.b == b.b,
     return ((Five){x.a + x.b, (uint8_t)y});)
CASE(Twelve, twelve, (Twelve x, Three y), ((Twelve){1, 2, 3}, (Three){4, 5, 6}),
     a.a == b.a && a.b == b.b && a.c == b.c, return ((Twelve){x.c + y.a, x.a + y.b, x.b + y.c});)
CASE(Sixteen, sixteen, (Sixteen x), ((Sixteen){1, 2}), a.a == b.a && a.b == b.b,
     return ((Sixteen){x.b, x.a * 7});)
CASE(Large, large, (Large x, uint64_t y), ((Large){1, 2, 3, 4}, 5),
     a.a == b.a && a.b == b.b && a.c == b.c && a.d == b.d,
     return ((Large){x.c, x.b + y, x.a, x.d * 2});)
CASE(Floats2, floats2, (Floats2 x, float y), ((Floats2){1.5f, 2.5f}, 3), a.a == b.a && a.b == b.b,
     return ((Floats2){x.b * y, x.a});)
CASE(Floats3, floats3, (Floats3 x, float y), ((Floats3){1.5f, 2.5f, 4.5f}, 3),
     a.a == b.a && a.b == b.b && a.c == b.c, return ((Floats3){x.c * y, x.a, x.b});)
CASE(Doubles4, doubles4, (Doubles4 x, double y), ((Doubles4){1.5, 2.5, 4.5, 5.5}, 3),
     a.a == b.a && a.b == b.b && a.c == b.c && a.d == b.d,
     return ((Doubles4){x.d * y, x.c, x.b, x.a});)
CASE(Mixed, mixed, (Mixed x, double y), ((Mixed){1.5, -2}, 3), a.a == b.a && a.b == b.b,
     return ((Mixed){x.a * y, x.b * 3});)
CASE(i128, wide_words, (uint64_t a, i128 b, uint8_t c, i128 d, uint8_t e, i128 f, uint8_t g, i128 h),
     (1, (i128)1 << 100, 3, -4, 5, (i128)6 << 70, 7, 8), a == b,
     return a + 3 * b + 5 * c + 7 * d + 11 * e + 13 * f + 17 * g + 19 * h;)
CASE(OneWide, one_wide, (uint8_t a, OneWide b, uint64_t c, OneWide d),
     (1, (OneWide){(i128)5 << 80}, 2, (OneWide){-9}), a.a == b.a, return ((OneWide){a + 3 * b.a + 5 * c + 7 * d.a});)
CASE(Wide, wide, (uint8_t a, Wide b), (3, (Wide){(i128)5 << 90, 7}), a.a == b.a && a.b == b.b,
     return ((Wide){b.a + a, b.b * 2});)

// Everything that comes after the registers are full.
CASE(double, full,
     (Floats3 a, Doubles4 b, Floats2 c, Floats3 d, float e, uint64_t f, uint64_t g, uint64_t h, uint64_t i,
      uint64_t j, uint64_t k, uint64_t l, Sixteen m, Three n, Large o, uint8_t p, Five q, int16_t r,
      Twelve s, Mixed t, bool u, Doubles4 v),
     ((Floats3){1, 2, 3}, (Doubles4){4, 5, 6, 7}, (Floats2){8, 9}, (Floats3){10, 11, 12}, 13, 14, 15, 16, 17,
      18, 19, 20, (Sixteen){21, 22}, (Three){23, 24, 25}, (Large){26, 27, 28, 29}, 30, (Five){31, 32}, -33,
      (Twelve){34, 35, 36}, (Mixed){37, 38}, true, (Doubles4){39, 40, 41, 42}),
     a == b,
     return a.a + 2 * a.b + 3 * a.c + 5 * b.a + 7 * b.d + 11 * c.a + 13 * c.b + 17 * d.a + 19 * d.c + 23 * e
         + 29 * (double)(f + g + h + i + j + k) + 31 * (double)l + 37 * (double)m.a + 41 * (double)m.b
         + 43 * n.a + 47 * n.c + 53 * (double)o.a + 59 * o.d + 61 * p + 67 * q.a + 71 * q.b + 73 * r
         + 79 * s.a + 83 * s.c + 89 * t.a + 97 * t.b + 101 * u + 103 * v.a + 107 * v.d;)

// An enum is a number to C. The last three of these are packed on Apple's stack.
CASE(Sign, signs,
     (Sign a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f, uint64_t g, uint64_t h, Colour i,
      Sign j, Sign k),
     (-1, 0, 0, 0, 0, 0, 0, 0, 7, -1, 1), a == b && (int64_t)a == -1,
     return (Sign)(a == -1 && i == 7 && j == -1 && k == 1 && b + c + d + e + f + g + h == 0 ? -1 : 1);)

// A slice is two arguments, and null if C likes when it is empty.
CASE(uint64_t, sum, (const uint32_t *a, size_t b), (((uint32_t[]){1, 2, 3}), 3), a == b,
     uint64_t all = b; for (size_t i = 0; i < b; i++) all += a[i]; return all;)
bool call_sum_null(uint64_t (*f)(const uint32_t *, size_t)) { return f(NULL, 0) == 0; }

// ---- Pointers in data

typedef struct Object Object;
typedef struct {
    uint64_t (*area)(const Object *, uint64_t);
    void (*grow)(Object *, uint64_t);
    uint64_t (*missing)(const Object *);
} Table;
struct Object { const Table *table; uint64_t side; };

static uint64_t square_area(const Object *it, uint64_t times) { return it->side * it->side * times; }
static void square_grow(Object *it, uint64_t by) { it->side += by; }
static const Table SQUARE = {square_area, square_grow, NULL};

Object *new_square(uint64_t side) {
    Object *it = malloc(sizeof *it);
    *it = (Object){&SQUARE, side};
    return it;
}

// It uses an object whose table may be our own.
uint64_t use_object(Object *it) {
    it->table->grow(it, 2);
    return it->table->area(it, 10) + (it->table->missing ? 1000000 : 0);
}

bool is_null(uint64_t (*f)(uint64_t)) { return f == NULL; }
bool are_same(uint64_t (*f)(uint64_t), uint64_t (*g)(uint64_t)) { return f == g; }

// ---- Registers, threads and stacks

typedef uint64_t (*Callback)(uint64_t);

uint64_t call(Callback f, uint64_t a) { return f(a); }

#ifdef __APPLE__
#define SYMBOL(name) "_" #name
#else
#define SYMBOL(name) #name
#endif

// `keeps_registers(f, a, results)` fills each register that a call has to keep, calls `f(a)`, and stores what
// is in them then. `on_stack(f, a, top)` calls `f(a)` on another stack.
#ifdef __x86_64__
__asm__(
    ".text\n.p2align 4\n.globl " SYMBOL(keeps_registers) "\n" SYMBOL(keeps_registers) ":\n"
    "pushq %rbx\n pushq %rbp\n pushq %r12\n pushq %r13\n pushq %r14\n pushq %r15\n pushq %rdx\n"
    "movq %rdi, %rax\n movq %rsi, %rdi\n"
    "movq $119, %rbx\n movq $120, %rbp\n movq $121, %r12\n movq $122, %r13\n movq $123, %r14\n movq $124, %r15\n"
    "callq *%rax\n popq %rdx\n"
    "movq %rbx, (%rdx)\n movq %rbp, 8(%rdx)\n movq %r12, 16(%rdx)\n movq %r13, 24(%rdx)\n movq %r14, 32(%rdx)\n"
    "movq %r15, 40(%rdx)\n popq %r15\n popq %r14\n popq %r13\n popq %r12\n popq %rbp\n popq %rbx\n retq\n"
    ".p2align 4\n.globl " SYMBOL(on_stack) "\n" SYMBOL(on_stack) ":\n"
    "pushq %rbp\n movq %rsp, %rbp\n movq %rdi, %rax\n movq %rsi, %rdi\n movq %rdx, %rsp\n"
    "callq *%rax\n movq %rbp, %rsp\n popq %rbp\n retq\n");
#else
__asm__(
    ".text\n.p2align 2\n.globl " SYMBOL(keeps_registers) "\n" SYMBOL(keeps_registers) ":\n"
    "stp x29, x30, [sp, #-176]!\n mov x29, sp\n"
    "stp x19, x20, [sp, #16]\n stp x21, x22, [sp, #32]\n stp x23, x24, [sp, #48]\n"
    "stp x25, x26, [sp, #64]\n stp x27, x28, [sp, #80]\n"
    "stp d8, d9, [sp, #96]\n stp d10, d11, [sp, #112]\n stp d12, d13, [sp, #128]\n"
    "stp d14, d15, [sp, #144]\n str x2, [sp, #160]\n"
    "mov x9, x0\n mov x0, x1\n"
    "mov x19, #119\n mov x20, #120\n mov x21, #121\n mov x22, #122\n mov x23, #123\n"
    "mov x24, #124\n mov x25, #125\n mov x26, #126\n mov x27, #127\n mov x28, #128\n"
    "fmov d8, x19\n fmov d9, x20\n fmov d10, x21\n fmov d11, x22\n"
    "fmov d12, x23\n fmov d13, x24\n fmov d14, x25\n fmov d15, x26\n"
    "blr x9\n"
    "ldr x2, [x29, #160]\n"
    "stp x19, x20, [x2]\n stp x21, x22, [x2, #16]\n stp x23, x24, [x2, #32]\n"
    "stp x25, x26, [x2, #48]\n stp x27, x28, [x2, #64]\n"
    "stp d8, d9, [x2, #80]\n stp d10, d11, [x2, #96]\n stp d12, d13, [x2, #112]\n"
    "stp d14, d15, [x2, #128]\n"
    "mov x9, sp\n sub x9, x9, x29\n str x9, [x2, #144]\n"
    "ldp x19, x20, [sp, #16]\n ldp x21, x22, [sp, #32]\n ldp x23, x24, [sp, #48]\n"
    "ldp x25, x26, [sp, #64]\n ldp x27, x28, [sp, #80]\n"
    "ldp d8, d9, [sp, #96]\n ldp d10, d11, [sp, #112]\n ldp d12, d13, [sp, #128]\n"
    "ldp d14, d15, [sp, #144]\n ldp x29, x30, [sp], #176\n ret\n"
    ".p2align 2\n.globl " SYMBOL(on_stack) "\n" SYMBOL(on_stack) ":\n"
    "stp x29, x30, [sp, #-16]!\n mov x29, sp\n mov x9, x0\n mov x0, x1\n mov sp, x2\n"
    "blr x9\n mov sp, x29\n ldp x29, x30, [sp], #16\n ret\n");
#endif
uint64_t keeps_registers(Callback f, uint64_t a, uint64_t *results);
uint64_t on_stack(Callback f, uint64_t a, void *top);

bool check_registers(Callback f, uint64_t a, uint64_t expected) {
    uint64_t kept[19];
#ifdef __x86_64__
    // rbx, rbp and r12 to r15. No vector register is kept.
    if (keeps_registers(f, a, kept) != expected) return false;
    for (uint64_t i = 0; i < 6; i++) {
        if (kept[i] != 119 + i) return false;
    }
    return true;
#endif
    if (keeps_registers(f, a, kept) != expected || kept[18] != 0) return false;
    for (uint64_t i = 0; i < 18; i++) {
        if (kept[i] != 119 + (i < 10 ? i : i - 10)) return false;
    }
    return true;
}

// The stack is far too small for the callback.
uint64_t call_on_small_stack(Callback f, uint64_t a) {
    char *stack = malloc(32768);
    memset(stack, 0x5a, 16384);
    uint64_t result = on_stack(f, a, (void *)(((uintptr_t)stack + 32768) & ~(uintptr_t)15));
    for (int i = 0; i < 16384; i++) {
        if (stack[i] != 0x5a) result = 0;
    }
    free(stack);
    return result;
}

typedef struct { Callback f; uint64_t from, sum; } Job;

static void *run(void *raw) {
    Job *job = raw;
    for (uint64_t i = 0; i < 100; i++) job->sum += job->f(job->from + i);
    return NULL;
}

// Calls it 100 times on each of 16 threads of C's, twice.
uint64_t call_on_threads(Callback f) {
    uint64_t sum = 0;
    for (int round = 0; round < 2; round++) {
        pthread_t threads[16];
        Job jobs[16];
        for (uint64_t i = 0; i < 16; i++) {
            jobs[i] = (Job){f, i * 1000, 0};
            pthread_create(&threads[i], NULL, run, &jobs[i]);
        }
        for (int i = 0; i < 16; i++) {
            pthread_join(threads[i], NULL);
            sum += jobs[i].sum;
        }
    }
    return sum;
}

static _Atomic uint64_t dropped;
uint64_t add_to_dropped(uint64_t amount) { return dropped += amount; }

// ---- A call that is suspended on a coroutine, and resumed only as its thread ends

// `switch_stacks(save, to)` stores the registers that a call has to keep, and the stack, and takes others.
#ifdef __x86_64__
__asm__(
    ".text\n.p2align 4\n.globl " SYMBOL(switch_stacks) "\n" SYMBOL(switch_stacks) ":\n"
    "pushq %rbx\n pushq %rbp\n pushq %r12\n pushq %r13\n pushq %r14\n pushq %r15\n"
    "movq %rsp, (%rdi)\n movq %rsi, %rsp\n"
    "popq %r15\n popq %r14\n popq %r13\n popq %r12\n popq %rbp\n popq %rbx\n retq\n");
#else
__asm__(
    ".text\n.p2align 2\n.globl " SYMBOL(switch_stacks) "\n" SYMBOL(switch_stacks) ":\n"
    "sub sp, sp, #160\n"
    "stp x19, x20, [sp]\n stp x21, x22, [sp, #16]\n stp x23, x24, [sp, #32]\n"
    "stp x25, x26, [sp, #48]\n stp x27, x28, [sp, #64]\n stp x29, x30, [sp, #80]\n"
    "stp d8, d9, [sp, #96]\n stp d10, d11, [sp, #112]\n stp d12, d13, [sp, #128]\n"
    "stp d14, d15, [sp, #144]\n mov x9, sp\n str x9, [x0]\n mov sp, x1\n"
    "ldp x19, x20, [sp]\n ldp x21, x22, [sp, #16]\n ldp x23, x24, [sp, #32]\n"
    "ldp x25, x26, [sp, #48]\n ldp x27, x28, [sp, #64]\n ldp x29, x30, [sp, #80]\n"
    "ldp d8, d9, [sp, #96]\n ldp d10, d11, [sp, #112]\n ldp d12, d13, [sp, #128]\n"
    "ldp d14, d15, [sp, #144]\n add sp, sp, #160\n ret\n");
#endif
void switch_stacks(void **save, void *to);

static void *scheduler, *coroutine;
static Callback suspended;
static uint64_t late_result;
static _Atomic bool is_finished;

void suspend(void) { switch_stacks(&coroutine, scheduler); }

static void coroutine_body(void) {
    late_result = suspended(1);
    switch_stacks(&coroutine, scheduler);
}

static void resume(void *unused) {
    (void)unused;
    switch_stacks(&scheduler, coroutine);
    is_finished = true;
}

// `f` runs until it suspends itself, and goes on in a destructor of a pthread key.
void start_suspended(Callback f) {
    static _Alignas(16) char stack[65536];
    uint64_t *top = (uint64_t *)(stack + sizeof stack) - 20;
    memset(top, 0, 160);
#ifdef __x86_64__
    top[6] = (uint64_t)coroutine_body;
#else
    top[11] = (uint64_t)coroutine_body;
#endif
    suspended = f;
    is_finished = false;
    pthread_key_t key;
    if (pthread_key_create(&key, resume) || pthread_setspecific(key, stack)) abort();
    switch_stacks(&scheduler, top);
}

static void *start(void *f) {
    start_suspended((Callback)f);
    return NULL;
}

void start_suspended_on_new_thread(Callback f) {
    pthread_t thread;
    if (pthread_create(&thread, NULL, start, (void *)f) || pthread_join(thread, NULL)) abort();
}

uint64_t wait_for_result(void) {
    while (!is_finished) sched_yield();
    return late_result;
}
