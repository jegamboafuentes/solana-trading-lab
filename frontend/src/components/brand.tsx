export function LabMark({ className = "h-10 w-10" }: { className?: string }) {
  return <img src="/lab-mark.png" alt="Solana Trading Lab" className={`${className} rounded-full`} />;
}

export function BrandMark({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-2">
      <a
        href="https://metaverseprofessional.tech/"
        target="_blank"
        rel="noreferrer"
        className="flex items-center gap-2 text-zinc-300 hover:text-white"
      >
        <img src="/metaverse-professional.svg" alt="Metaverse Professional" className="h-8 w-8 rounded-full" />
        {compact ? null : (
          <span className="text-[11px] leading-tight">
            Created by
            <span className="block font-medium text-zinc-100">Metaverse Professional</span>
          </span>
        )}
      </a>
    </div>
  );
}

export function AuthorCredit() {
  return (
    <p className="text-[11px] text-zinc-500">
      Author{" "}
      <a href="https://enriquegamboa.info/" target="_blank" rel="noreferrer" className="text-zinc-300 hover:text-white">
        Enrique Gamboa
      </a>
    </p>
  );
}
