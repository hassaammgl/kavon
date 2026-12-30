use std::io::{self, Read};

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let n: i64 = input.trim().parse().unwrap();
    let mut total: i64 = 0;
    let mut i: i64 = 1;
    while i <= n {
        total += i;
        i += 1;
    }
    println!("{}", total);
}
