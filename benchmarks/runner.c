/* Tiny measurement launcher: runner <metrics-file> <program> [args...]
 *
 * Forks/execs the child (inheriting stdin/stdout/stderr), waits with wait4(),
 * and writes "<wall-seconds> <maxrss-kB> <exit-code>" to <metrics-file>.
 * Using a tiny C launcher avoids the parent Python process inflating the
 * child's reported max RSS on Linux.
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: runner <metrics-file> <program> [args...]\n");
        return 2;
    }

    struct timespec start, end;
    clock_gettime(CLOCK_MONOTONIC, &start);

    pid_t pid = fork();
    if (pid < 0) {
        perror("fork");
        return 2;
    }
    if (pid == 0) {
        execvp(argv[2], &argv[2]);
        fprintf(stderr, "execvp %s: %s\n", argv[2], strerror(errno));
        _exit(127);
    }

    int status = 0;
    struct rusage usage;
    if (wait4(pid, &status, 0, &usage) < 0) {
        perror("wait4");
        return 2;
    }
    clock_gettime(CLOCK_MONOTONIC, &end);

    double elapsed = (double)(end.tv_sec - start.tv_sec) +
                     (double)(end.tv_nsec - start.tv_nsec) / 1e9;
    int exit_code = WIFEXITED(status) ? WEXITSTATUS(status)
                                      : 128 + WTERMSIG(status);

    FILE *metrics = fopen(argv[1], "w");
    if (metrics == NULL) {
        perror("fopen");
        return 2;
    }
    fprintf(metrics, "%.9f %ld %d\n", elapsed, usage.ru_maxrss, exit_code);
    fclose(metrics);
    return 0;
}
