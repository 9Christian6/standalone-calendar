use std::io::{self, BufRead};

use caldata::IcalParser;

fn main() -> anyhow::Result<()> {
    for line in io::stdin().lock().lines() {
        let line = line?;
        let calendar: String = serde_json::from_str(&line)?;
        let result = IcalParser::from_slice(calendar.as_bytes())
            .expect_one()
            .and_then(|calendar| calendar.into_objects().map(|_| ()));
        match result {
            Ok(()) => println!("OK"),
            Err(error) => println!("{}", serde_json::to_string(&error.to_string())?),
        }
    }
    Ok(())
}
