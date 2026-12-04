/** Password strength for the meter (Week 13, D-071). zxcvbn-ts (OWASP's suggestion) is loaded only on
 * the pages with a new-password box: word lists the rest of the dashboard doesn't need.
 * The server's rules decide what is allowed (POST /api/auth/password-check); the meter only guides. */

export const MIN_PASSWORD_LENGTH = 15;

export interface Strength {
  score: 0 | 1 | 2 | 3 | 4;
  warning: string;
  suggestions: string[];
}

type Checker = (password: string, inputs: string[]) => Strength;
let loading: Promise<Checker> | null = null;

export function strengthChecker(): Promise<Checker> {
  loading ??= (async () => {
    // Keyboard patterns, common English words and first names. The 47,000 breached passwords are
    // checked by the server, and the surname and Wikipedia lists are left out: together they would
    // make this a ~850 kB download on a phone.
    const [{ ZxcvbnFactory }, graphs, commonWords, firstnames, translations] = await Promise.all([
      import("@zxcvbn-ts/core"),
      import("@zxcvbn-ts/language-common/dist/adjacencyGraphs.json.mjs"),
      import("@zxcvbn-ts/language-en/dist/commonWords.json.mjs"),
      import("@zxcvbn-ts/language-en/dist/firstnames.json.mjs"),
      import("@zxcvbn-ts/language-en/dist/translations.mjs"),
    ]);
    const factory = new ZxcvbnFactory({
      translations: translations.default,
      graphs: graphs.default,
      dictionary: { "commonWords-en": commonWords.default, "firstnames-en": firstnames.default },
    });
    return (password: string, inputs: string[]) => {
      const r = factory.check(password, inputs);
      return { score: r.score as Strength["score"], warning: r.feedback.warning ?? "", suggestions: r.feedback.suggestions };
    };
  })();
  return loading;
}

export const STRENGTH_LABELS = ["Very weak", "Weak", "Fair", "Strong", "Very strong"] as const;
