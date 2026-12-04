export type NavItem = { href: string; label: string; phase: number; description: string };

/** Navigation for the 12 sections plus Alerts. `phase` is the phase that delivers the section's real content. */
export const NAV: NavItem[] = [
  { href: "/", label: "Overview", phase: 1, description: "System status and market summary" },
  { href: "/gold", label: "Gold Intelligence", phase: 2, description: "XAUUSD charts, levels and AI overlays" },
  { href: "/markets", label: "Live Markets", phase: 2, description: "Forex, crypto and intermarket prices" },
  { href: "/analysts", label: "AI Analyst Team", phase: 3, description: "Nine analyst roles, bias and accuracy" },
  { href: "/debate", label: "Debate Room", phase: 4, description: "Structured debate transcripts" },
  { href: "/consensus", label: "Consensus Centre", phase: 4, description: "Weighted votes, risk status, trade plan" },
  { href: "/news", label: "News Intelligence", phase: 2, description: "Sourced, timestamped news feed" },
  { href: "/calendar", label: "Economic Calendar", phase: 2, description: "High-impact economic releases" },
  { href: "/paper", label: "Paper Trading", phase: 6, description: "Virtual account and simulated fills" },
  { href: "/performance", label: "Performance Analytics", phase: 6, description: "Prediction accuracy, equity and drawdown" },
  { href: "/models", label: "Model Management", phase: 3, description: "Model registry and routing" },
  { href: "/alerts", label: "Alerts", phase: 7, description: "Alert history and rule settings" },
  { href: "/settings", label: "Settings", phase: 8, description: "Risk limits, providers and models" },
];
