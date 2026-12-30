use std::io::{self, Read};

fn collatz_steps(mut n: i64) -> i64 {
    let mut steps: i64 = 0;
    while n != 1 {
        if n % 2 == 0 {
            n /= 2;
        } else {
            n = n * 3 + 1;
        }
        steps += 1;
    }
    steps
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let n: i32 = input.trim().parse().unwrap();
    let mut total: i64 = 0;
    let mut i: i32 = 1;
    while i <= n {
        total += collatz_steps(i as i64);
        i += 1;
    }
    println!("{}", total);
}
