// Cloudflare Worker - harici zamanlayici (GitHub cron'unun yerine)
// Dashboard > Workers & Pages > Create > Worker -> bu dosyayi yapistir.
// Ayarlar > Triggers > Cron Trigger: "*/15 * * * *"  (veya "*/30 * * * *")
// Ayarlar > Variables: GH_REPO=gokhan1/bitget-signal-bot, GH_PAT=<fine-grained PAT>
export default {
  async scheduled(event, env, ctx) {
    const url = `https://api.github.com/repos/${env.GH_REPO}/actions/workflows/signal.yml/dispatches`;
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${env.GH_PAT}`,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "bitget-signal-bot-trigger",
      },
    });
    console.log("dispatch", res.status, await res.text());
  },
};
