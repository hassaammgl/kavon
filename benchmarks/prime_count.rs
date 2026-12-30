use std::io::{self, Read};

fn is_prime(n: i32) -> i32 {
    if n < 2 {
        return 0;
    }
    let mut d: i32 = 2;
    while d * d <= n {
        if n % d == 0 {
            return 0;
        }
        d += 1;
    }
    1
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let n: i32 = input.trim().parse().unwrap();
    let mut count: i32 = 0;
    let mut i: i32 = 2;
    while i <= n {
        if is_prime(i) != 0 {
            count += 1;
        }
        i += 1;
    }
    println!("{}", count);
}
