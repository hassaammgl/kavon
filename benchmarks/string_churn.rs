use std::io::{self, Read};

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let n: i32 = input.trim().parse().unwrap();
    let base = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ!!";
    let mut total: i64 = 0;
    for _ in 0..n {
        let mut a = format!("{}xy", base);
        let b = a.clone();
        let c = &b[1..61];
        total += c.len() as i64;
        a = String::from("x");
    }
    println!("{}", total);
}
