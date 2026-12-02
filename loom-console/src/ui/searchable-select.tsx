import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Check, ChevronDown, Search } from "lucide-react";

export interface SelectOption {
  value: string;
  label: string;
  subtitle?: string;
}

interface SearchableSelectProps {
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  ariaLabel: string;
  placeholder?: string;
  searchThreshold?: number;
}

export function SearchableSelect({
  value,
  options,
  onChange,
  ariaLabel,
  placeholder = "Select...",
  searchThreshold = 10,
}: SearchableSelectProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [flipUp, setFlipUp] = useState(false);
  const [highlightIdx, setHighlightIdx] = useState(0);
  const wrapRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const showSearch = options.length >= searchThreshold;
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter(
      (o) =>
        o.label.toLowerCase().includes(q) ||
        (o.subtitle && o.subtitle.toLowerCase().includes(q)) ||
        o.value.toLowerCase().includes(q),
    );
  }, [options, query]);

  const current = options.find((o) => o.value === value);

  useEffect(() => {
    if (!open) return;
    const rect = wrapRef.current?.getBoundingClientRect();
    if (rect) {
      const spaceBelow = window.innerHeight - rect.bottom;
      setFlipUp(spaceBelow < 260 && rect.top > spaceBelow);
    }
    const idx = Math.max(0, filtered.findIndex((o) => o.value === value));
    setHighlightIdx(idx);
    if (showSearch) {
      requestAnimationFrame(() => searchRef.current?.focus());
    }
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
        setQuery("");
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [open, showSearch, value, filtered]);

  const commit = (next: string) => {
    onChange(next);
    setOpen(false);
    setQuery("");
  };

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (!open) {
      if (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        setOpen(true);
      }
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
      setQuery("");
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlightIdx((i) => (filtered.length ? (i + 1) % filtered.length : 0));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlightIdx((i) => (filtered.length ? (i - 1 + filtered.length) % filtered.length : 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = filtered[highlightIdx];
      if (target) commit(target.value);
    }
  };

  return (
    <div ref={wrapRef} role="presentation" className="select-wrap" onKeyDown={onKeyDown}>
      <button
        type="button"
        className="select-trigger"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => {
          setOpen((v) => !v);
          setQuery("");
        }}
      >
        <span className="select-trigger-label">{current ? current.label : placeholder}</span>
        <ChevronDown size={14} className={open ? "select-chevron open" : "select-chevron"} />
      </button>

      {open ? (
        <div
          className={`select-menu glass ${flipUp ? "flip-up" : ""}`}
          role="listbox"
          aria-label={ariaLabel}
        >
          {showSearch ? (
            <div className="select-search">
              <Search size={13} aria-hidden="true" />
              <input
                ref={searchRef}
                type="search"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setHighlightIdx(0);
                }}
                placeholder="Filter options..."
                aria-label={`Filter ${ariaLabel}`}
              />
            </div>
          ) : null}
          <div className="select-list">
            {filtered.length === 0 ? (
              <div className="select-empty muted small">No matches</div>
            ) : (
              filtered.map((opt, idx) => {
                const isActive = opt.value === value;
                const isHl = idx === highlightIdx;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    role="option"
                    aria-selected={isActive}
                    className={`select-option ${isActive ? "active" : ""} ${isHl ? "highlighted" : ""}`}
                    onMouseEnter={() => setHighlightIdx(idx)}
                    onClick={() => commit(opt.value)}
                  >
                    <span className="select-option-text">
                      <strong>{opt.label}</strong>
                      {opt.subtitle ? <small className="muted">{opt.subtitle}</small> : null}
                    </span>
                    {isActive ? <Check size={13} aria-hidden="true" /> : null}
                  </button>
                );
              })
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
