// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// The C half of calls.rt. The C compiler decides here how each value is passed.

#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef uint64_t (*Callback)(uint64_t);
typedef struct { double a; int64_t b; } Mixed;
typedef struct { uint64_t a, b, c; } Large;
typedef double (*Many)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint8_t, double, float, Mixed, Large);

double many(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f, uint64_t g, uint8_t h, double i,
            float j, Mixed k, Large l) {
    return a + 2 * b + 3 * c + 5 * d + 7 * e + 11 * f + 13 * g + 17 * h + 19 * i + 23 * j + 29 * k.a + 31 * k.b
        + 37 * l.a + 41 * l.b + 43 * l.c;
}

// Whether `f` is `many` for these arguments.
int is_many(Many f) {
    Mixed k = {1.5, -9};
    Large l = {10, 11, 12};
    return f(1, 2, 3, 4, 5, 6, 7, 200, 8.5, 2.25f, k, l) == many(1, 2, 3, 4, 5, 6, 7, 200, 8.5, 2.25f, k, l);
}

Mixed swap(Mixed it) { return (Mixed){(double)it.b, (int64_t)it.a}; }
Large turn(Large it) { return (Large){it.b, it.c, it.a}; }
int is_swap(Mixed (*f)(Mixed)) { Mixed it = f((Mixed){3, 4}); return it.a == 4 && it.b == 3; }
int is_turn(Large (*f)(Large)) { Large it = f((Large){1, 2, 3}); return it.a == 2 && it.b == 3 && it.c == 1; }

uint64_t call(Callback f, uint64_t a) { return f(a); }

// `keeps(f, a, results)` fills each register that a call has to keep, calls `f(a)`, and stores what is in them then.
// `on_stack(f, a, top)` calls `f(a)` on another stack.
__asm__(
    ".text\n.globl _keeps\n_keeps:\n"
    "pushq %rbp\n pushq %rbx\n pushq %r12\n pushq %r13\n pushq %r14\n pushq %r15\n pushq %rdx\n"
    "movq %rdi, %rax\n movq %rsi, %rdi\n"
    "movq $101, %rbx\n movq $102, %rbp\n movq $103, %r12\n movq $104, %r13\n movq $105, %r14\n movq $106, %r15\n"
    "callq *%rax\n popq %rdx\n"
    "movq %rbx, (%rdx)\n movq %rbp, 8(%rdx)\n movq %r12, 16(%rdx)\n movq %r13, 24(%rdx)\n movq %r14, 32(%rdx)\n"
    "movq %r15, 40(%rdx)\n"
    "popq %r15\n popq %r14\n popq %r13\n popq %r12\n popq %rbx\n popq %rbp\n retq\n"
    ".globl _on_stack\n_on_stack:\n"
    "pushq %rbp\n movq %rsp, %rbp\n movq %rdi, %rax\n movq %rsi, %rdi\n movq %rdx, %rsp\n callq *%rax\n"
    "movq %rbp, %rsp\n popq %rbp\n retq\n");
uint64_t keeps(Callback f, uint64_t a, uint64_t *results);
uint64_t on_stack(Callback f, uint64_t a, void *top);

int keeps_registers(Callback f, uint64_t a, uint64_t expected) {
    uint64_t kept[6];
    if (keeps(f, a, kept) != expected) return 0;
    for (uint64_t i = 0; i < 6; i++) if (kept[i] != 101 + i) return 0;
    return 1;
}

// The stack is far too small for the callback. If that uses it, the result is 0.
uint64_t call_on_small_stack(Callback f, uint64_t a) {
    enum { SIZE = 32768 };
    char *stack = malloc(SIZE);
    memset(stack, 0x5a, SIZE / 2);
    uint64_t result = on_stack(f, a, (void *)(((uintptr_t)stack + SIZE) & ~(uintptr_t)15));
    for (int i = 0; i < SIZE / 2; i++) if (stack[i] != 0x5a) result = 0;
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
