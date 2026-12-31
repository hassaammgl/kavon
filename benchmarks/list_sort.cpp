#include <cstdio>
#include <vector>

int main() {
    int n = 0;
    if (std::scanf("%d", &n) != 1) return 1;
    std::vector<int> xs;
    xs.reserve(n);
    long long seed = 12345;
    long long total = 0;
    for (int i = 0; i < n; ++i) {
        seed = (seed * 1103515245LL + 12345) % 2147483647LL;
        xs.push_back(static_cast<int>(seed % 100000));
    }
    for (int i = 1; i < n; ++i) {
        int key = xs[i];
        int j = i - 1;
        while (j >= 0 && xs[j] > key) {
            xs[j + 1] = xs[j];
            --j;
        }
        xs[j + 1] = key;
    }
    for (int i = 0; i < n; ++i) {
        total += static_cast<long long>(xs[i]) * static_cast<long long>(i + 1);
    }
    std::printf("%lld\n", total);
    return 0;
}
