// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Visittray: directory, appointments, documents and review queue.
//!
//! Research and non-clinical use only. Synthetic data only. Not a medical device.
//! No real PHI.

pub mod api;
pub mod channel;
pub mod cli;
pub mod error;
pub mod migrate;
pub mod parse;
pub mod service;
pub mod store;
pub mod timeutil;
pub mod ui;

#[cfg(feature = "ai")]
pub mod ai;

pub use error::{AppError, BadRequest, Forbidden, NotFound, PayloadTooLarge};
pub use service::Visittray;
pub use store::{Principal, Store};

pub const VERSION: &str = "0.2.0";
pub const COPYRIGHT: &str = "Copyright 2026 Roy Woods";
