/* Which network a PIP address (from the home-network listener) belongs to, said in plain words. Tailscale hands
   out addresses in 100.64.0.0/10 (100.64.x.x - 100.127.x.x); those work from anywhere while Tailscale is on. */

/** A Tailscale address (100.64.0.0/10 or a *.ts.net name): reachable from anywhere while Tailscale is on. */
export function isTailscaleUrl(url: string): boolean {
  let host: string;
  try { host = new URL(url).hostname; } catch { return false; }
  const m = /^100\.(\d+)\.\d+\.\d+$/.exec(host);
  return (!!m && Number(m[1]) >= 64 && Number(m[1]) <= 127) || host.endsWith(".ts.net");
}

export function lanUrlLabel(url: string): string {
  let host: string;
  try { host = new URL(url).hostname; } catch { return "This computer's address"; }
  const m = /^(\d+)\.(\d+)\.\d+\.\d+$/.exec(host);
  if (m) {
    const a = Number(m[1]), b = Number(m[2]);
    if (a === 100 && b >= 64 && b <= 127) return "Through Tailscale (works anywhere, also on mobile data)";
    if (a === 169 && b === 254) return "Direct link only (no router in between)";
    return "On your home network (same Wi-Fi only)";
  }
  if (host.endsWith(".ts.net")) return "Through Tailscale (works anywhere, also on mobile data)";
  return "On your home network by name (same Wi-Fi only)";
}
