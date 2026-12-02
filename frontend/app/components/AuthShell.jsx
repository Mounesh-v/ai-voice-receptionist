export default function AuthShell({ title, subtitle, children }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-[#F7F8F5] px-4 py-10">
      <div className="w-full max-w-md rounded-2xl border border-[#E2E7E1] bg-white p-8 shadow-[0_1px_2px_rgba(22,36,32,0.04)]">
        <div className="text-center">
          <div className="mx-auto inline-flex items-center gap-2 rounded-full bg-[#E6F2EE] px-3 py-1 text-xs font-medium text-[#2A7B67]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#2A7B67]" />
            <span>MediVoice</span>
          </div>
          <h1 className="mt-4 font-heading text-2xl font-semibold text-[#162420]">{title}</h1>
          <p className="mt-2 text-sm text-[#5D6E68]">{subtitle}</p>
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
      <span className="text-sm font-medium text-[#162420]">{label}</span>
      <input
        id={id}
        type={type}
        value={value}
        onChange={onChange}
        autoComplete={autoComplete}
        placeholder={placeholder}
        minLength={minLength}
        required
        className="mt-1.5 w-full rounded-xl border border-[#E2E7E1] bg-[#F7F8F5] px-3.5 py-2.5 text-sm text-[#162420] outline-none placeholder:text-[#5D6E68]/70 transition-colors focus:border-[#2A7B67] focus:bg-white focus:ring-2 focus:ring-[#2A7B67]/15"
      />
    </label>
  );
}

export function AuthButton({ children, loading }) {
  return (
    <button
      type="submit"
      disabled={loading}
      className="mt-6 w-full rounded-xl hover:bg-[#0c5f4a] px-4 py-2.5 text-sm font-semibold text-white  transition-colors bg-[#216353] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67] focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
    >
      {loading ? "Please wait..." : children}
    </button>
  );
}
