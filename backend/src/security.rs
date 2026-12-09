use aes_gcm::{
    Aes256Gcm, KeyInit, Nonce,
    aead::{Aead, OsRng, rand_core::RngCore},
};
use thiserror::Error;

use std::sync::{Arc, OnceLock};

use anyhow::Context;
use argon2::{Argon2, PasswordHash, PasswordHasher, PasswordVerifier, password_hash::SaltString};
use tokio::sync::Semaphore;

// Shared across EPP and HTTPS. Hold the permit inside the blocking job so
// cancellation of its async caller cannot bypass the concurrency limit.
static PASSWORD_JOBS: OnceLock<Arc<Semaphore>> = OnceLock::new();
const MAX_PASSWORD_JOBS: usize = 2;

async fn password_job<T: Send + 'static>(
    job: impl FnOnce() -> T + Send + 'static,
) -> anyhow::Result<T> {
    let permit = PASSWORD_JOBS
        .get_or_init(|| Arc::new(Semaphore::new(MAX_PASSWORD_JOBS)))
        .clone()
        .acquire_owned()
        .await
        .context("password worker limit closed")?;
    tokio::task::spawn_blocking(move || {
        let _permit = permit;
        job()
    })
    .await
    .context("password worker failed")
}

pub(crate) async fn verify_password(hash: String, password: String) -> anyhow::Result<bool> {
    password_job(move || {
        PasswordHash::new(&hash).ok().is_some_and(|hash| {
            Argon2::default()
                .verify_password(password.as_bytes(), &hash)
                .is_ok()
        })
    })
    .await
}

pub(crate) async fn hash_password(password: String) -> anyhow::Result<String> {
    password_job(move || {
        let salt = SaltString::generate(&mut OsRng);
        Argon2::default()
            .hash_password(password.as_bytes(), &salt)
            .map(|hash| hash.to_string())
            .map_err(|_| anyhow::anyhow!("failed to hash password"))
    })
    .await?
}

#[allow(dead_code)]
pub trait SecretCipher: Send + Sync {
    fn encrypt(&self, plaintext: &[u8]) -> Result<String, SecretCipherError>;
    fn decrypt(&self, ciphertext: &str) -> Result<Vec<u8>, SecretCipherError>;
}

#[allow(dead_code)]
pub struct AesGcmSecretCipher {
    cipher: Aes256Gcm,
}

#[allow(dead_code)]
impl AesGcmSecretCipher {
    pub fn from_hex(key: &str) -> Result<Self, SecretCipherError> {
        let bytes = hex::decode(key).map_err(|_| SecretCipherError::InvalidKey)?;
        if bytes.len() != 32 {
            return Err(SecretCipherError::InvalidKey);
        }
        let key = aes_gcm::Key::<Aes256Gcm>::from_slice(&bytes);
        Ok(Self {
            cipher: Aes256Gcm::new(key),
        })
    }
}

#[allow(dead_code)]
impl SecretCipher for AesGcmSecretCipher {
    fn encrypt(&self, plaintext: &[u8]) -> Result<String, SecretCipherError> {
        let mut nonce_bytes = [0u8; 12];
        OsRng.fill_bytes(&mut nonce_bytes);
        let nonce = Nonce::from_slice(&nonce_bytes);
        let encrypted = self
            .cipher
            .encrypt(nonce, plaintext)
            .map_err(|_| SecretCipherError::EncryptionFailed)?;
        let mut encoded = nonce_bytes.to_vec();
        encoded.extend(encrypted);
        Ok(hex::encode(encoded))
    }

    fn decrypt(&self, ciphertext: &str) -> Result<Vec<u8>, SecretCipherError> {
        let encoded = hex::decode(ciphertext).map_err(|_| SecretCipherError::InvalidCiphertext)?;
        if encoded.len() < 12 {
            return Err(SecretCipherError::InvalidCiphertext);
        }
        let (nonce, encrypted) = encoded.split_at(12);
        self.cipher
            .decrypt(Nonce::from_slice(nonce), encrypted)
            .map_err(|_| SecretCipherError::DecryptionFailed)
    }
}

#[derive(Debug, Error, Clone, PartialEq, Eq)]
#[allow(dead_code)]
pub enum SecretCipherError {
    #[error("secret encryption key must be 32 bytes encoded as hexadecimal")]
    InvalidKey,
    #[error("secret encryption failed")]
    EncryptionFailed,
    #[error("ciphertext is invalid")]
    InvalidCiphertext,
    #[error("ciphertext authentication failed")]
    DecryptionFailed,
}

#[cfg(test)]
mod tests {
    use super::{
        AesGcmSecretCipher, MAX_PASSWORD_JOBS, SecretCipher, SecretCipherError, hash_password,
        password_job, verify_password,
    };
    use std::sync::Arc;

    const KEY: &str = "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f";

    #[tokio::test]
    async fn password_hashes_keep_existing_argon2_semantics() {
        let hash = hash_password("secret".to_owned()).await.unwrap();
        assert!(
            verify_password(hash.clone(), "secret".to_owned())
                .await
                .unwrap()
        );
        assert!(!verify_password(hash, "wrong".to_owned()).await.unwrap());
        assert!(
            !verify_password("invalid".to_owned(), "secret".to_owned())
                .await
                .unwrap()
        );
    }

    #[tokio::test(flavor = "current_thread")]
    async fn password_work_does_not_block_runtime() {
        let (started_tx, started_rx) = tokio::sync::oneshot::channel();
        let (release_tx, release_rx) = std::sync::mpsc::channel();
        let job = tokio::spawn(password_job(move || {
            started_tx.send(()).unwrap();
            release_rx
                .recv_timeout(std::time::Duration::from_secs(2))
                .is_ok()
        }));
        started_rx.await.unwrap();
        tokio::time::sleep(std::time::Duration::from_millis(5)).await;
        release_tx.send(()).unwrap();
        assert!(job.await.unwrap().unwrap());
    }

    #[tokio::test]
    async fn limits_concurrent_password_work() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        let active = Arc::new(AtomicUsize::new(0));
        let peak = Arc::new(AtomicUsize::new(0));
        let mut jobs = Vec::new();
        for _ in 0..8 {
            let active = active.clone();
            let peak = peak.clone();
            jobs.push(tokio::spawn(password_job(move || {
                let count = active.fetch_add(1, Ordering::SeqCst) + 1;
                peak.fetch_max(count, Ordering::SeqCst);
                std::thread::sleep(std::time::Duration::from_millis(20));
                active.fetch_sub(1, Ordering::SeqCst);
            })));
        }
        for job in jobs {
            job.await.unwrap().unwrap();
        }
        assert!(peak.load(Ordering::SeqCst) <= MAX_PASSWORD_JOBS);
        assert_eq!(active.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn encrypts_and_decrypts_without_reusing_ciphertext() {
        let cipher = AesGcmSecretCipher::from_hex(KEY).unwrap();
        let first = cipher.encrypt(b"contact-secret").unwrap();
        let second = cipher.encrypt(b"contact-secret").unwrap();
        assert_ne!(first, second);
        assert_eq!(cipher.decrypt(&first).unwrap(), b"contact-secret");
    }

    #[test]
    fn rejects_tampering_and_wrong_keys() {
        let cipher = AesGcmSecretCipher::from_hex(KEY).unwrap();
        let mut encrypted = cipher.encrypt(b"contact-secret").unwrap();
        encrypted.push('0');
        assert!(matches!(
            cipher.decrypt(&encrypted),
            Err(SecretCipherError::InvalidCiphertext | SecretCipherError::DecryptionFailed)
        ));
        let other = AesGcmSecretCipher::from_hex(
            "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
        )
        .unwrap();
        let original = cipher.encrypt(b"contact-secret").unwrap();
        assert_eq!(
            other.decrypt(&original),
            Err(SecretCipherError::DecryptionFailed)
        );
    }

    #[test]
    fn validates_key_format() {
        assert!(matches!(
            AesGcmSecretCipher::from_hex("00"),
            Err(SecretCipherError::InvalidKey)
        ));
        assert!(matches!(
            AesGcmSecretCipher::from_hex("not-hex"),
            Err(SecretCipherError::InvalidKey)
        ));
    }
}
