/**
 * Tests for shareLink.ts — partage sécurisé du PV avec la direction.
 *
 * @vitest-environment node
 *
 * Invariants critiques :
 * - Le code de lecture n'est jamais transmis au serveur (l'enveloppe seule l'est)
 * - Wrap avec le code → unwrap avec le bon code → clé identique
 * - Mauvais code → WrongPasswordError (jamais d'échec silencieux)
 * - Deux wraps différents (aléatoire) → enveloppes différentes
 * - Sections en clair (sans nonce) et chiffrées déchiffrées correctement
 */

import { describe, it, expect } from "vitest";
import { generateDEK, WrongPasswordError, decryptSection, encryptSection } from "./vault";
import {
  generateReadCode,
  wrapShareKey,
  unwrapShareKey,
  createSharePackage,
  decryptSharedSections,
  normalizeReadCode,
  b64encode,
  b64decode,
  type SharedSection,
} from "./shareLink";

describe("generateReadCode", () => {
  it("produit 12 caractères de l'alphabet Crockford sans ambiguïté", () => {
    const code = generateReadCode();
    expect(code).toHaveLength(12);
    const alphabet = "ABCDEFGHJKMNPQRSTVWXYZ23456789";
    for (const c of code) {
      expect(alphabet).toContain(c);
    }
    // Jamais de caractères ambigus I/L/O/U
    expect(code).not.toMatch(/[ILOU]/);
  });

  it("deux codes successifs sont différents", () => {
    const a = generateReadCode();
    const b = generateReadCode();
    expect(a).not.toBe(b);
  });

  it("rejection sampling : les octets biaisés (>= 240) sont rejetés", () => {
    // Flux déterministe : 16 octets rejetés (240..255) puis 30 acceptés (0..29)
    const feed = [
      ...Array.from({ length: 16 }, (_, i) => 240 + i),
      ...Array.from({ length: 30 }, (_, i) => i),
    ];
    let pos = 0;
    const original = crypto.getRandomValues;
    // @ts-expect-error mock volontaire
    crypto.getRandomValues = (arr: Uint8Array) => {
      for (let i = 0; i < arr.length; i++) {
        arr[i] = feed[(pos + i) % feed.length];
      }
      pos += arr.length;
      return arr;
    };
    try {
      const code = generateReadCode(2);
      // Après 8 appels de 2 octets (16 rejets), les octets 0 et 1 arrivent :
      // code = alphabet[0] + alphabet[1] = "AB"
      expect(code).toBe("AB");
      expect(pos).toBeGreaterThan(16); // les rejets ont bien eu lieu
    } finally {
      crypto.getRandomValues = original;
    }
  });

  it("distribution uniforme (pas de biais modulo)", () => {
    // L'ancien code (modulo brut) favorisait les indices 0..15 : ratio
    // attendu 9/8 = 1.125. Avec le rejection sampling, le ratio max/min
    // reste < 1.10 sur 200 000 caractères (uniforme + bruit).
    const alphabet = "ABCDEFGHJKMNPQRSTVWXYZ23456789";
    const counts: Record<string, number> = {};
    for (let i = 0; i < 25000; i++) {
      for (const c of generateReadCode()) counts[c] = (counts[c] ?? 0) + 1;
    }
    const values = Object.values(counts);
    const max = Math.max(...values);
    const min = Math.min(...values);
    expect(Object.keys(counts)).toHaveLength(alphabet.length); // tous les caractères sortent
    expect(max / min).toBeLessThan(1.1);
  });
});

describe("wrapShareKey / unwrapShareKey", () => {
  it("round-trip : bon code → clé identique", async () => {
    const dek = generateDEK();
    const code = generateReadCode();
    const envelope = await wrapShareKey(dek, code);

    // L'enveloppe ne contient pas le code en clair
    expect(envelope).not.toContain(code);

    const recovered = await unwrapShareKey(envelope, code);
    expect(Buffer.from(recovered).equals(Buffer.from(dek))).toBe(true);
  });

  it("mauvais code → WrongPasswordError", async () => {
    const dek = generateDEK();
    const envelope = await wrapShareKey(dek, generateReadCode());
    await expect(unwrapShareKey(envelope, "AAAAAAAA")).rejects.toThrow(WrongPasswordError);
  });

  it("enveloppe corrompue → erreur (jamais d'échec silencieux)", async () => {
    const dek = generateDEK();
    const envelope = await wrapShareKey(dek, generateReadCode());
    const tampered = envelope.replace('"algo":"argon2id"', '"algo":"argon2idx"');
    await expect(unwrapShareKey(tampered, "AAAAAAAA")).rejects.toThrow();
  });

  it("deux wraps de la même clé produisent des enveloppes différentes", async () => {
    const dek = generateDEK();
    const code = "ABCD1234";
    const e1 = await wrapShareKey(dek, code);
    const e2 = await wrapShareKey(dek, code);
    expect(e1).not.toBe(e2);
  });
});

describe("b64 helpers", () => {
  it("round-trip b64", () => {
    const bytes = new Uint8Array([0, 1, 2, 250, 255, 128]);
    expect(Array.from(b64decode(b64encode(bytes)))).toEqual(Array.from(bytes));
  });
});

describe("decryptSharedSections", () => {
  it("déchiffre les sections chiffrées (nonce présent)", async () => {
    const dek = generateDEK();
    const plain = new TextEncoder().encode("Décision approuvée à l'unanimité");
    const { ciphertext, nonce } = await encryptSection(dek, plain);

    const sections: SharedSection[] = [{
      position: 0,
      title: "Décision",
      content: b64encode(ciphertext),
      nonce: b64encode(nonce),
    }];
    const out = await decryptSharedSections(dek, sections);
    expect(out).toHaveLength(1);
    expect(out[0].text).toBe("Décision approuvée à l'unanimité");
  });

  it("laisse les sections en clair (sans nonce) telles quelles", async () => {
    const dek = generateDEK();
    const sections: SharedSection[] = [{
      position: 0,
      title: "Sans coffre",
      content: b64encode(new TextEncoder().encode("texte en clair")),
      nonce: null,
    }];
    const out = await decryptSharedSections(dek, sections);
    expect(out[0].text).toBe("texte en clair");
  });
});

describe("createSharePackage", () => {
  async function encrypted(dek: Uint8Array, title: string, visibility: string, text: string) {
    const { ciphertext, nonce } = await encryptSection(dek, new TextEncoder().encode(text));
    return { title, visibility, content: b64encode(ciphertext), nonce: b64encode(nonce) };
  }

  it("le code ouvre les sections partagées, sans donner la clé du coffre", async () => {
    const dek = generateDEK();
    const internal = await encrypted(dek, "Interne", "interne", "stratégie de négociation");
    const pkg = await createSharePackage(
      [internal, await encrypted(dek, "Décision", "partage", "horaires d'été")], dek);

    expect(pkg.sections.map(s => s.title)).toEqual(["Décision"]);
    const shareKey = await unwrapShareKey(pkg.envelope, pkg.code);
    expect((await decryptSharedSections(shareKey, pkg.sections))[0].text).toBe("horaires d'été");

    // La clé obtenue par la direction n'est pas celle du coffre et n'ouvre rien d'autre
    expect(Buffer.from(shareKey).equals(Buffer.from(dek))).toBe(false);
    await expect(
      decryptSection(shareKey, b64decode(internal.content), b64decode(internal.nonce)),
    ).rejects.toThrow();
  });

  it("deux partages du même PV ont des clés différentes", async () => {
    const dek = generateDEK();
    const s = [await encrypted(dek, "D", "partage", "x")];
    const [a, b] = [await createSharePackage(s, dek), await createSharePackage(s, dek)];
    const ka = await unwrapShareKey(a.envelope, a.code);
    const kb = await unwrapShareKey(b.envelope, b.code);
    expect(Buffer.from(ka).equals(Buffer.from(kb))).toBe(false);
  });

  it("un PV en clair est chiffré pour le partage", async () => {
    const plain = b64encode(new TextEncoder().encode("texte en clair"));
    const pkg = await createSharePackage([{ title: "D", visibility: "partage", content: plain, nonce: null }], null);
    expect(pkg.sections[0].content).not.toBe(plain);
    const key = await unwrapShareKey(pkg.envelope, pkg.code);
    expect((await decryptSharedSections(key, pkg.sections))[0].text).toBe("texte en clair");
  });

  it("coffre verrouillé → erreur, jamais de partage illisible", async () => {
    const s = await encrypted(generateDEK(), "D", "partage", "x");
    await expect(createSharePackage([s], null)).rejects.toThrow();
  });
});

describe("normalizeReadCode", () => {
  it("accepte minuscules, espaces et tirets", () => {
    expect(normalizeReadCode(" abcd-efgh 2345 ")).toBe("ABCDEFGH2345");
  });
});
