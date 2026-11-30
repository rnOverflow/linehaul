import { AnimatePresence, motion } from "framer-motion";

function Flap({ ch }: { ch: string }) {
  const narrow = ch === "." || ch === "%" || ch === ":" || ch === " ";
  return (
    <span className={`flap${narrow ? " narrow" : ""}`} aria-hidden="true">
      <AnimatePresence initial={false} mode="popLayout">
        <motion.span
          key={ch}
          initial={{ rotateX: 88, opacity: 0.2 }}
          animate={{ rotateX: 0, opacity: 1 }}
          exit={{ rotateX: -88, opacity: 0 }}
          transition={{ duration: 0.26, ease: "easeOut" }}
        >
          {ch === " " ? " " : ch}
        </motion.span>
      </AnimatePresence>
    </span>
  );
}

/** Mechanical counter. Only the characters that change flip. */
export function SplitFlap({ value, width, label }: { value: string | number; width: number; label: string }) {
  const text = String(value).padStart(width, " ").slice(-width);
  return (
    <div role="img" aria-label={`${label}: ${value}`}>
      <div className="flap-label">{label}</div>
      <div className="flaps">{text.split("").map((c, i) => <Flap key={i} ch={c} />)}</div>
    </div>
  );
}
