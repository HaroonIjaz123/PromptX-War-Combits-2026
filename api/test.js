module.exports = async (req, res) => {
  const { GEMINI_API_KEY: key, GEMINI_MODEL: model } = process.env;
  if (!key || !model) {
    return res.status(500).json({ hasKey: !!key, hasModel: !!model });
  }
  const r = await fetch(
    `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`,
    {
      method: "POST",
      headers: { "x-goog-api-key": key, "Content-Type": "application/json" },
      body: JSON.stringify({ contents: [{ parts: [{ text: "Say: Team is ready" }] }] }),
    }
  );
  const data = await r.json();
  res.status(r.status).json({
    reply: data.candidates?.[0]?.content?.parts?.[0]?.text,
    error: data.error?.message,
  });
};
