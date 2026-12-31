use std::io::{self, Read};

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let n: usize = input.trim().parse().unwrap();
    let mut xs: Vec<i32> = Vec::with_capacity(n);
    let mut seed: i64 = 12345;
    let mut total: i64 = 0;
    for _ in 0..n {
        seed = (seed * 1103515245 + 12345) % 2147483647;
        xs.push((seed % 100000) as i32);
    }
    for i in 1..n {
        let key = xs[i];
        let mut j = i as isize - 1;
        while j >= 0 && xs[j as usize] > key {
            xs[(j + 1) as usize] = xs[j as usize];
            j -= 1;
        }
        xs[(j + 1) as usize] = key;
    }
    for i in 0..n {
        total += xs[i] as i64 * (i as i64 + 1);
    }
    println!("{}", total);
}
