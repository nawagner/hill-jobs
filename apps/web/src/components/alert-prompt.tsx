import { Link } from "react-router";

interface AlertPromptProps {
  heading: string;
  text: string;
  /** Subscribe page link, from alertLink(). */
  to: string;
  className?: string;
}

/** Box that invites a visitor to get matching jobs by email. */
export function AlertPrompt({ heading, text, to, className = "" }: AlertPromptProps) {
  return (
    <aside
      aria-label="Job alerts"
      className={`flex flex-col items-start gap-4 rounded-lg bg-navy-900 p-6 text-left sm:flex-row sm:items-center sm:justify-between ${className}`}
    >
      <div>
        <p className="font-display text-xl font-bold text-white">{heading}</p>
        <p className="mt-1 text-sm text-navy-200 font-body">{text}</p>
      </div>
      <Link
        to={to}
        className="inline-flex shrink-0 items-center rounded-md bg-gold-500 px-5 py-2.5 text-sm font-semibold text-navy-950 font-body transition-colors hover:bg-gold-400 focus:outline-none focus:ring-2 focus:ring-gold-400/50 focus:ring-offset-2 focus:ring-offset-navy-900"
      >
        Subscribe to Job Alerts
      </Link>
    </aside>
  );
}
