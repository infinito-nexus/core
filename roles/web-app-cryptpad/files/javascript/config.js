const Nacl = require("tweetnacl/nacl-fast");

const { CRYPTPAD_ADMINISTRATOR_SIGNING_SEED, CRYPTPAD_MAX_UPLOAD_SIZE } = process.env;

if (!CRYPTPAD_ADMINISTRATOR_SIGNING_SEED || !CRYPTPAD_MAX_UPLOAD_SIZE) {
  console.error("CRYPTPAD_ADMINISTRATOR_SIGNING_SEED and CRYPTPAD_MAX_UPLOAD_SIZE must be set");
  process.exit(1);
}

const signingSeed = new Uint8Array(Buffer.from(CRYPTPAD_ADMINISTRATOR_SIGNING_SEED, "hex"));
const { publicKey } = Nacl.sign.keyPair.fromSeed(signingSeed);

module.exports = {
  adminKeys: [Buffer.from(publicKey).toString("base64")],
  maxUploadSize: Number(CRYPTPAD_MAX_UPLOAD_SIZE),
  filePath: "./datastore/",
  blockPath: "./block",
  blobPath: "./blob",
  blobStagingPath: "./data/blobstage",
  archivePath: "./data/archive",
  pinPath: "./data/pins",
  taskPath: "./data/tasks",
  decreePath: "./data/decrees",
  logPath: false,
  logToStdout: true,
  logLevel: "warn",
};
