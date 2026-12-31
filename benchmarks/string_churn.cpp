#include <cstdio>
#include <string>

int main() {
    int n = 0;
    if (std::scanf("%d", &n) != 1) return 1;
    const std::string base = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ!!";
    long long total = 0;
    for (int i = 0; i < n; ++i) {
        std::string a = base + "xy";
        std::string b = a;
        std::string c = b.substr(1, 60);
        total += static_cast<long long>(c.size());
        a = "x";
    }
    std::printf("%lld\n", total);
    return 0;
}
