#include <cstdio>
#include <unordered_map>

int main() {
    int n = 0;
    if (std::scanf("%d", &n) != 1) return 1;
    std::unordered_map<int, int> m;
    long long total = 0;
    for (int i = 0; i < n; ++i) {
        int key = (i * 37) % 50021;
        m[key] = i;
    }
    for (int i = 0; i < n; ++i) {
        int key = (i * 37) % 50021;
        auto it = m.find(key);
        if (it != m.end()) total += static_cast<long long>(it->second);
    }
    for (int i = 0; i < 50021; ++i) {
        int key = (i * 37) % 50021;
        if (key < 25000) {
            m.erase(key);
        }
    }
    std::printf("%lld %zu\n", total, m.size());
    return 0;
}
