const CACHE_TTL_MS = 30 * 60 * 1000;
const cache = new Map();

const OVERPASS_ENDPOINTS = [
  'https://overpass-api.de/api/interpreter',
  'https://overpass.kumi.systems/api/interpreter',
  'https://maps.mail.ru/osm/tools/overpass/api/interpreter'
];

module.exports = async function handler(req, res) {
  if (req.method !== 'GET') {
    return res.status(405).json({ error: 'Method Not Allowed' });
  }

  const city = String(req.query.city || 'Bengaluru').trim();
  const specialty = String(req.query.specialty || 'clinic').trim();
  const cacheKey = `${city.toLowerCase()}|${specialty.toLowerCase()}`;

  const cached = cache.get(cacheKey);
  if (cached && cached.expiresAt > Date.now()) {
    return res.status(200).json({ ...cached.payload, cached: true });
  }

  try {
    const geoUrl = `https://nominatim.openstreetmap.org/search?format=json&limit=1&q=${encodeURIComponent(`${city}, India`)}`;
    const geoRes = await fetch(geoUrl, {
      headers: { 'User-Agent': 'MyDoctorG/1.0 (contact@mydoctorg.app)' },
      signal: AbortSignal.timeout(6000)
    });
    const geoData = await geoRes.json().catch(() => []);
    const first = Array.isArray(geoData) ? geoData[0] : null;

    if (!first?.lat || !first?.lon) {
      return res.status(200).json({ doctors: [], source: 'osm' });
    }

    const lat = Number(first.lat);
    const lon = Number(first.lon);
    const radiusMeters = 3500;

    const query = `[out:json][timeout:8];(node["amenity"~"clinic|doctors|hospital"](around:${radiusMeters},${lat},${lon});way["amenity"~"clinic|doctors|hospital"](around:${radiusMeters},${lat},${lon}););out center 15;`;

    let elements = [];
    let lastError = null;

    for (const endpoint of OVERPASS_ENDPOINTS) {
      try {
        const overpassRes = await fetch(endpoint, {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: `data=${encodeURIComponent(query)}`,
          signal: AbortSignal.timeout(7500)
        });
        if (!overpassRes.ok) {
          lastError = `Overpass HTTP ${overpassRes.status}`;
          continue;
        }
        const overpassData = await overpassRes.json().catch(() => ({}));
        elements = Array.isArray(overpassData.elements) ? overpassData.elements : [];
        break;
      } catch (err) {
        lastError = err?.message || 'Overpass request failed';
      }
    }

    if (!elements.length && cached?.payload?.doctors?.length) {
      return res.status(200).json({ ...cached.payload, stale: true, error: lastError });
    }

    if (!elements.length && lastError) {
      return res.status(200).json({ doctors: [], source: 'osm', error: lastError });
    }

    const specLower = specialty.toLowerCase();
    const doctors = elements
      .map((el) => {
        const tags = el.tags || {};
        const name = tags.name || tags['name:en'] || '';
        const phone = tags.phone || tags['contact:phone'] || tags.mobile || '';
        return {
          name,
          specialty: tags['healthcare:speciality'] || specialty,
          city,
          clinic: tags.operator || tags.amenity || 'Clinic',
          phone,
          displayPhone: phone,
          verified: false,
          source: 'osm',
          whatsappOptIn: false
        };
      })
      .filter((d) => d.name)
      .sort((a, b) => {
        const aMatch = `${a.name} ${a.specialty}`.toLowerCase().includes(specLower) ? -1 : 0;
        const bMatch = `${b.name} ${b.specialty}`.toLowerCase().includes(specLower) ? -1 : 0;
        if (aMatch !== bMatch) return aMatch - bMatch;
        return (b.phone ? 1 : 0) - (a.phone ? 1 : 0);
      })
      .slice(0, 10);

    const payload = { doctors, source: 'osm' };
    cache.set(cacheKey, { expiresAt: Date.now() + CACHE_TTL_MS, payload });
    return res.status(200).json(payload);
  } catch (err) {
    if (cached?.payload?.doctors?.length) {
      return res.status(200).json({ ...cached.payload, stale: true, error: err?.message });
    }
    return res.status(200).json({ doctors: [], source: 'osm', error: err?.message || 'OSM lookup failed' });
  }
};