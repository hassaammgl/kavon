#include <cstdio>

int main() {
    long long n = 0;
    if (std::scanf("%lld", &n) != 1) {
        return 1;
    }
    long long total = 0;
    for (long long i = 1; i <= n; ++i) {
        total += i;
    }
    std::printf("%lld\n", total);
    return 0;
}
