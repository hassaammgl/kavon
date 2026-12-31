#include <cstdio>
#include <functional>
#include <queue>
#include <vector>

int main() {
    int n = 0;
    if (std::scanf("%d", &n) != 1) return 1;
    std::priority_queue<long long, std::vector<long long>, std::greater<long long>> pq;
    long long seed = 12345;
    long long total = 0;
    for (int i = 0; i < n; ++i) {
        seed = (seed * 1103515245LL + 12345) % 2147483647LL;
        pq.push(seed);
    }
    for (int i = 0; i < n; ++i) {
        total += pq.top();
        pq.pop();
    }
    std::printf("%lld\n", total);
    return 0;
}
