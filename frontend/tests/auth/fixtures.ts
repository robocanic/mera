export const AUTHENTICATED = {
  user: {
    id: "42",
    email: "user@example.com",
    display_name: "Mera User",
    role: "user",
  },
  csrf_token: "A".repeat(43),
  config: {
    max_message_length: 32_768,
    storage_enabled: false,
    max_upload_bytes: 536_870_912,
    max_attachments_per_message: 10,
    multipart_threshold_bytes: 16_777_216,
    multipart_part_size_bytes: 8_388_608,
  },
} as const;
