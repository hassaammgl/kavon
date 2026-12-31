use std::cmp::Reverse;
use std::collections::BinaryHeap;
use std::io::{self, Read};

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let n: i32 = input.trim().parse().unwrap();
    let mut pq: BinaryHeap<Reverse<i64>> = BinaryHeap::new();
    let mut seed: i64 = 12345;
    let mut total: i64 = 0;
    for _ in 0..n {
        seed = (seed * 1103515245 + 12345) % 2147483647;
        pq.push(Reverse(seed));
    }
    for _ in 0..n {
        total += pq.pop().unwrap().0;
    }
    println!("{}", total);
}
