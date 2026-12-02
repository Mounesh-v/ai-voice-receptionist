import { Stethoscope } from "lucide-react";

export default function AuthShell({ title, subtitle, children }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4 py-8">
      <div className="w-full max-w-md rounded-2xl border border-border bg-card p-8 shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-white">
            <Stethoscope className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div>
            <p className="text-sm font-semibold leading-none text-foreground">MediVoice</p>
            <p className="mt-0.5 text-xs text-muted">City Care Hospital</p>
          </div>
        </div>

        <div className="mt-6">
          <h1 className="text-2xl font-medium tracking-tight text-foreground">{title}</h1>
          <p className="mt-1.5 text-sm text-text">{subtitle}</p>
        </div>
        {children}
      </div>
    </div>
  );
}

export function AuthField({
  id,
  label,
  type = "text",
  value,
  onChange,
  autoComplete,
  placeholder,
  minLength,
}) {
  return (
    <label className="block" htmlFor={id}>
      <span className="text-sm font-medium text-foreground">{label}</span>
      <input
        id={id}
        type={type}
        value={value}
        onChange={onChange}
        autoComplete={autoComplete}
        placeholder={placeholder}
        minLength={minLength}
        required
        className="mt-1.5 w-full rounded-lg border border-border bg-background px-3.5 py-2.5 text-sm text-foreground outline-none transition-colors placeholder:text-muted focus:border-accent focus:bg-card focus:ring-2 focus:ring-accent/15"
      />
    </label>
  );
}

export function AuthButton({ children, loading }) {
  return (
    <button
      type="submit"
      disabled={loading}
      className="mt-6 h-10 w-full rounded-lg bg-accent px-4 text-sm font-medium text-white transition-colors hover:bg-[#09565e] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
    >
      {loading ? "Signing in" : children}
    </button>
  );
}
