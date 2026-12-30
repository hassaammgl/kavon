#include <cstdio>

int main() {
    int values[16] = {3, 1, 4, 1, 5, 9, 2, 6, 5, 3, 5, 8, 9, 7, 9, 3};
    long long rounds = 0;
    if (std::scanf("%lld", &rounds) != 1) {
        return 1;
    }
    long long total = 0;
    for (long long r = 0; r < rounds; ++r) {
        int index = static_cast<int>(r % 16);
        values[index] += 1;
        for (int i = 0; i < 16; ++i) {
            total += values[i];
        }
    }
    std::printf("%lld\n", total);
    return 0;
}
