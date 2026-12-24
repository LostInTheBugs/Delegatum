/**
 * shareLink.ts — Partage sécurisé d'un PV avec la direction (lien + code).
 *
 * Flux :
 *   1. Créateur : génère une clé aléatoire propre à ce lien, rechiffre les
 *      sections partagées avec elle, puis chiffre cette clé sous un code de
 *      lecture (Argon2id, mêmes paramètres que le coffre). Le serveur reçoit
 *      l'enveloppe et la copie chiffrée, jamais le code.
 *   2. Direction (sans compte) : ouvre /p/<token>, saisit le code → retrouve
 *      la clé du lien → déchiffre les sections dans SON navigateur.
 *
 * La clé du coffre (DEK) n'est JAMAIS mise dans l'enveloppe : elle ouvre tous
 * les PV de la délégation, y compris les sections internes.
 */
import {
  DEFAULT_KDF_PARAMS,
  KdfParams,
  decryptSection,
  deriveKEKFromCode,
  encryptSection,
  generateDEK,
  unwrapDEK,
  wrapDEK,
} from "./vault";

// ── Helpers b64 ───────────────────────────────────────────────────

export function b64encode(bytes: Uint8Array): string {
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}

export function b64decode(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export interface ShareEnvelope {
  algo: "argon2id";
  salt: string; // b64
  nonce: string; // b64
  wrapped: string; // b64
  params: KdfParams;
}

export interface SharedSection {
  position: number;
  title: string;
  content: string; // b64 ciphertext (ou clair si coffre inactif)
  nonce: string | null; // b64
}

// ── Code de lecture ───────────────────────────────────────────────

const CODE_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"; // Crockford, sans I/L/O/U

/** Code de lecture : 12 caractères lisibles (~59 bits d'entropie — la clé
 *  enveloppée vit côté serveur, donc on veut de la marge contre une attaque
 *  hors ligne par l'hébergeur; 8 caractères (~40 bits) était trop court. */
export function generateReadCode(length = 12): string {
  const alphabetLen = CODE_ALPHABET.length
  // Rejection sampling : 256 % 30 = 16 → sans rejet, les indices 0..15
  // sortiraient 9 fois sur 256 contre 8 pour 16..29 (biais modulo). On
  // n'accepte que les octets < 240 (multiple de 30 le plus proche) :
  // chaque caractère est alors parfaitement uniforme.
  const limit = 256 - (256 % alphabetLen)
  let code = ""
  while (code.length < length) {
    const rnd = crypto.getRandomValues(new Uint8Array(length - code.length))
    for (let i = 0; i < rnd.length; i++) {
      if (rnd[i] < limit) code += CODE_ALPHABET[rnd[i] % alphabetLen]
    }
  }
  return code
}

/** Saisie du code : minuscules, espaces et tirets acceptés. */
export function normalizeReadCode(raw: string): string {
  return raw.replace(/[^0-9a-zA-Z]/g, "").toUpperCase();
}

/** Chiffre la clé d'un lien sous son code de lecture. */
export async function wrapShareKey(shareKey: Uint8Array, code: string): Promise<string> {
  const wrapped = await wrapDEK(shareKey, code);
  const envelope: ShareEnvelope = {
    algo: "argon2id",
    salt: b64encode(wrapped.kdfSalt),
    nonce: b64encode(wrapped.nonce),
    wrapped: b64encode(wrapped.wrapped),
    params: wrapped.kdfParams,
  };
  return JSON.stringify(envelope);
}

/**
 * Prépare un partage : copie des sections `partage`, rechiffrée sous une clé
 * neuve. `dek` sert à lire les sections du coffre (inutile si le PV est en clair).
 */
export async function createSharePackage(
  sections: { title: string; visibility: string; content: string; nonce: string | null }[],
  dek: Uint8Array | null,
): Promise<{ code: string; envelope: string; sections: SharedSection[] }> {
  const shareKey = generateDEK();
  try {
    const out: SharedSection[] = [];
    for (const s of sections.filter(x => x.visibility === "partage")) {
      let plain = b64decode(s.content);
      if (s.nonce) {
        if (!dek) throw new Error("Le coffre est verrouillé");
        plain = await decryptSection(dek, plain, b64decode(s.nonce));
      }
      const enc = await encryptSection(shareKey, plain);
      out.push({
        position: out.length,
        title: s.title,
        content: b64encode(enc.ciphertext),
        nonce: b64encode(enc.nonce),
      });
    }
    const code = generateReadCode();
    return { code, envelope: await wrapShareKey(shareKey, code), sections: out };
  } finally {
    shareKey.fill(0);
  }
}

/**
 * Retrouve la clé du lien depuis l'enveloppe, avec le code de lecture.
 * Lance WrongPasswordError si le code est incorrect.
 */
export async function unwrapShareKey(
  envelopeJson: string,
  code: string,
): Promise<Uint8Array> {
  const env: ShareEnvelope = JSON.parse(envelopeJson);
  return unwrapDEK(
    b64decode(env.wrapped),
    b64decode(env.nonce),
    code,
    b64decode(env.salt),
    env.params ?? DEFAULT_KDF_PARAMS,
  );
}

/**
 * Déchiffre les sections partagées avec la clé du lien.
 * Retourne [{ position, title, text }] — clair côté client uniquement.
 */
export async function decryptSharedSections(
  shareKey: Uint8Array,
  sections: SharedSection[],
): Promise<{ position: number; title: string; text: string }[]> {
  const out: { position: number; title: string; text: string }[] = [];
  for (const s of sections) {
    if (s.nonce) {
      const plain = await decryptSection(shareKey, b64decode(s.content), b64decode(s.nonce));
      out.push({ position: s.position, title: s.title, text: new TextDecoder().decode(plain) });
    } else {
      // Section en clair (coffre inactif) — le contenu est du texte brut encodé
      out.push({ position: s.position, title: s.title, text: new TextDecoder().decode(b64decode(s.content)) });
    }
  }
  return out;
}

/** Dérive la KEK depuis le code (pour vérification éventuelle). */
export function deriveReadKEK(code: string, salt: Uint8Array, params: KdfParams = DEFAULT_KDF_PARAMS) {
  return deriveKEKFromCode(code, salt, params);
}
