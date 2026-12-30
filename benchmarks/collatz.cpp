#include <cstdio>

long long collatz_steps(long long n) {
    long long steps = 0;
    while (n != 1) {
        if (n % 2 == 0) {
            n = n / 2;
        } else {
            n = n * 3 + 1;
        }
        ++steps;
    }
    return steps;
}

int main() {
    int n = 0;
    if (std::scanf("%d", &n) != 1) {
        return 1;
    }
    long long total = 0;
    for (int i = 1; i <= n; ++i) {
        total += collatz_steps(i);
    }
    std::printf("%lld\n", total);
    return 0;
}
