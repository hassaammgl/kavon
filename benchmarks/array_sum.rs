use std::io::{self, Read};

fn main() {
    let mut values: [i32; 16] = [3, 1, 4, 1, 5, 9, 2, 6, 5, 3, 5, 8, 9, 7, 9, 3];
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let rounds: i64 = input.trim().parse().unwrap();
    let mut total: i64 = 0;
    let mut r: i64 = 0;
    while r < rounds {
        let index = (r % 16) as usize;
        values[index] += 1;
        let mut i: usize = 0;
        while i < 16 {
            total += values[i] as i64;
            i += 1;
        }
        r += 1;
    }
    println!("{}", total);
}
