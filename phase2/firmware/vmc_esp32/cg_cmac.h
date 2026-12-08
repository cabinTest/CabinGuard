// AES-128-CMAC and HMAC-SHA256 for the VMC, working with both ESP32 Arduino cores:
//   core 3.x (mbedtls 3): mbedtls_cipher_cmac
//   core 4.x (mbedtls 4 / TF-PSA-Crypto): the PSA crypto API (CMAC moved out of the public mbedtls API)
#pragma once
#include "mbedtls/md.h"

#if !__has_include("mbedtls/cmac.h")
#include "psa/crypto.h"
static inline bool cg_aes_cmac(const uint8_t key[16], const uint8_t *in, size_t len, uint8_t out[16]) {
  static psa_key_id_t id = 0;
  if (id == 0) {
    if (psa_crypto_init() != PSA_SUCCESS) return false;
    psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_usage_flags(&a, PSA_KEY_USAGE_SIGN_MESSAGE);
    psa_set_key_algorithm(&a, PSA_ALG_CMAC);
    psa_set_key_type(&a, PSA_KEY_TYPE_AES);
    psa_set_key_bits(&a, 128);
    if (psa_import_key(&a, key, 16, &id) != PSA_SUCCESS) { id = 0; return false; }
  }
  size_t n = 0;
  return psa_mac_compute(id, PSA_ALG_CMAC, in, len, out, 16, &n) == PSA_SUCCESS && n == 16;
}
// HMAC-SHA256 with the (single) 32-byte SecOC key of the stop request
static inline bool cg_hmac_sha256(const uint8_t key[32], const uint8_t *in, size_t len, uint8_t out[32]) {
  static psa_key_id_t id = 0;
  if (id == 0) {
    if (psa_crypto_init() != PSA_SUCCESS) return false;
    psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_usage_flags(&a, PSA_KEY_USAGE_SIGN_MESSAGE);
    psa_set_key_algorithm(&a, PSA_ALG_HMAC(PSA_ALG_SHA_256));
    psa_set_key_type(&a, PSA_KEY_TYPE_HMAC);
    psa_set_key_bits(&a, 256);
    if (psa_import_key(&a, key, 32, &id) != PSA_SUCCESS) { id = 0; return false; }
  }
  size_t n = 0;
  return psa_mac_compute(id, PSA_ALG_HMAC(PSA_ALG_SHA_256), in, len, out, 32, &n) == PSA_SUCCESS && n == 32;
}
#else
#include "mbedtls/cmac.h"
static inline bool cg_aes_cmac(const uint8_t key[16], const uint8_t *in, size_t len, uint8_t out[16]) {
  return mbedtls_cipher_cmac(mbedtls_cipher_info_from_type(MBEDTLS_CIPHER_AES_128_ECB), key, 128, in, len, out) == 0;
}
static inline bool cg_hmac_sha256(const uint8_t key[32], const uint8_t *in, size_t len, uint8_t out[32]) {
  return mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), key, 32, in, len, out) == 0;
}
#endif
