use std::collections::HashMap;
use std::io::{self, Read};

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let n: i32 = input.trim().parse().unwrap();
    let mut m: HashMap<i32, i32> = HashMap::new();
    let mut total: i64 = 0;
    for i in 0..n {
        let key = (i * 37) % 50021;
        m.insert(key, i);
    }
    for i in 0..n {
        let key = (i * 37) % 50021;
        if let Some(value) = m.get(&key) {
            total += *value as i64;
        }
    }
    for i in 0..50021 {
        let key = (i * 37) % 50021;
        if key < 25000 {
            m.remove(&key);
        }
    }
    println!("{} {}", total, m.len());
}
