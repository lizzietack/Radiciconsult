export type NavItem = { href: string; label: string; phase: number; description: string; group: NavGroup };
export type NavGroup = "" | "Markets" | "AI team" | "Trading" | "System";

/** Navigation for the 12 sections plus Alerts, in sidebar order. `phase` is the phase that delivered the section. */
export const NAV: NavItem[] = [
  { href: "/", label: "Overview", phase: 1, group: "", description: "System status and market summary" },
  { href: "/gold", label: "Gold Intelligence", phase: 2, group: "Markets", description: "XAUUSD charts, levels and AI overlays" },
  { href: "/markets", label: "Live Markets", phase: 2, group: "Markets", description: "Forex, crypto and intermarket prices" },
  { href: "/news", label: "News Intelligence", phase: 2, group: "Markets", description: "Sourced, timestamped news feed" },
  { href: "/calendar", label: "Economic Calendar", phase: 2, group: "Markets", description: "High-impact economic releases" },
  { href: "/analysts", label: "AI Analyst Team", phase: 3, group: "AI team", description: "Nine analyst roles, bias and accuracy" },
  { href: "/debate", label: "Debate Room", phase: 4, group: "AI team", description: "Structured debate transcripts" },
  { href: "/consensus", label: "Consensus Centre", phase: 4, group: "AI team", description: "Weighted votes, risk status, trade plan" },
  { href: "/models", label: "Model Management", phase: 3, group: "AI team", description: "Model registry and routing" },
  { href: "/paper", label: "Paper Trading", phase: 6, group: "Trading", description: "Virtual account and simulated fills" },
  { href: "/performance", label: "Performance Analytics", phase: 6, group: "Trading", description: "Prediction accuracy, equity and drawdown" },
  { href: "/backtest", label: "Backtesting", phase: 7, group: "Trading", description: "Rules on stored history; decision replay" },
  { href: "/alerts", label: "Alerts", phase: 7, group: "System", description: "Alert history and rule settings" },
  { href: "/settings", label: "Settings", phase: 8, group: "System", description: "Risk limits, providers and models" },
];
