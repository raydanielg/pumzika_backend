// Run with "bun seeder.ts" from api/. Django owns persistence and pricing.
import { existsSync } from "node:fs";

type Listing = [
  photo: string, title: string, area: string, kind: string, price: number,
  bedrooms: number, host: number, description: string, status?: string,
];

const listings: Listing[] = [
  ["villa", "Arusha Garden Villa", "Njiro", "VILLA", 150000, 4, 0, "A private garden and shaded veranda at the foot of Mount Meru."],
  ["house", "Stone Town Heritage House", "Stone Town", "HOUSE", 120000, 3, 0, "A restored Zanzibari townhouse a short walk from the old harbour."],
  ["apartment", "Oceanview Apartment — Masaki", "Masaki", "APARTMENT", 85000, 2, 0, "A bright two-bedroom apartment near the beach with fibre WiFi and backup power."],
  ["beach", "Kendwa Beach Retreat", "Kendwa", "RESORT", 265000, 2, 1, "Step from your terrace onto white sand and swim in clear water at high tide."],
  ["lodge", "Meru Forest Lodge", "Sakina", "LODGE", 180000, 2, 2, "Listen to birds at breakfast before a day out exploring Arusha."],
  ["pool", "The Palm Hideaway", "Nungwi", "VILLA", 320000, 3, 1, "A secluded pool surrounded by tropical greenery and a short path to the village."],
  ["home", "Mbezi Family House", "Mbezi", "HOUSE", 220000, 4, 0, "A large family kitchen, outdoor dining and a walled garden in Mbezi."],
  ["terrace", "Kigamboni Courtyard", "Kigamboni", "GUEST_HOUSE", 110000, 1, 0, "A quiet garden suite with a shaded reading corner on the south coast."],
  ["hillside", "Ibungu Hills Cottage", "Uyole", "HOUSE", 96000, 2, 2, "A hillside cottage with long views over the Southern Highlands."],
  ["lake", "Lake Victoria Suites", "Buzuruga", "HOTEL", 170000, 1, 2, "Lakeside sunsets and a spacious suite with a private balcony."],
  ["deck", "The Sunset Deck", "Kendwa", "RESORT", 240000, 2, 1, "A breezy deck beside the pool and a garden path down to the sea."],
  ["palms", "Mikocheni Pool House", "Mikocheni", "VILLA", 185000, 2, 0, "A peaceful pool house with a private entrance and outdoor lounge."],
  ["courtyard", "Old Town Courtyard", "Stone Town", "GUEST_HOUSE", 125000, 1, 1, "An airy courtyard behind the carved doors of the old town.", "SUBMITTED"],
  ["bay", "Coral Bay Residences", "Kigamboni", "RESORT", 270000, 3, 0, "A coastal residence with a pool overlooking the bay.", "UNDER_REVIEW"],
];

const data = {
  hosts: ["host", "neema", "baraka"],
  guests: ["guest", "asha", "amina", "daniel", "farida", "grace", "hamisi", "iman", "joseph", "kelvin", "leila", "mariam"],
  staff: "operations",
  listings: listings.map(([photo, title, area, kind, price, bedrooms, host, description, status = "PUBLISHED"]) =>
    ({photo, title, area, kind, price, bedrooms, host, description, status})),
  comments: ["Everything was ready when we arrived. The host gave us excellent directions.",
    "Comfortable beds and a lovely spot for breakfast.", "A quiet stay with a very welcoming host.",
    "We appreciated the early check-in and the local recommendations.", "A good base for exploring the area."],
  // Days relative to the first run. Positive offsets are upcoming trips.
  offsets: [-42, -30, -19, -8, 14],
};

if (Bun.argv.includes("--json")) {
  console.log(JSON.stringify(data));
} else {
  const python = process.env.PYTHON || (existsSync(import.meta.dir + "/.venv/bin/python") ? ".venv/bin/python" : "python3");
  const result = Bun.spawnSync([python, "manage.py", "seed_demo", "--stdin"], {
    cwd: import.meta.dir, stdin: Buffer.from(JSON.stringify(data)), stdout: "inherit", stderr: "inherit",
  });
  process.exit(result.exitCode);
}
