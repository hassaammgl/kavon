#include <cstdio>

int is_prime(int n) {
    if (n < 2) {
        return 0;
    }
    int d = 2;
    while (d * d <= n) {
        if (n % d == 0) {
            return 0;
        }
        ++d;
    }
    return 1;
}

int main() {
    int n = 0;
    if (std::scanf("%d", &n) != 1) {
        return 1;
    }
    int count = 0;
    for (int i = 2; i <= n; ++i) {
        if (is_prime(i) != 0) {
            ++count;
        }
    }
    std::printf("%d\n", count);
    return 0;
}
