/**
 * Text from an agent or a tool, shown so that it cannot pretend to be something else.
 *
 * Some characters are invisible or reverse the direction of text, so a path could look different
 * from what it is. They are replaced with visible codes such as \u{202E}.
 */

const HIDDEN = /((?!\n)\p{C}|\p{Zl}|\p{Zp}|(?! )\p{Zs}|\p{Default_Ignorable_Code_Point})/u

const LONG = 1500

export function ExactText({ text, label }: { text: string; label: string }) {
  // Splitting on a group puts the matches at the odd positions.
  const parts = text.split(HIDDEN)
  return (
    <figure>
      <pre
        tabIndex={0}
        aria-label={label}
        className="max-h-80 overflow-y-auto rounded-md bg-sunken p-3 font-mono text-xs leading-relaxed break-all whitespace-pre-wrap"
      >
        {parts.map((part, index) =>
          index % 2 ? (
            <mark key={index} className="rounded-sm bg-mark px-0.5 text-on-mark">
              {`\\u{${part.codePointAt(0)?.toString(16).toUpperCase() ?? ''}}`}
            </mark>
          ) : (
            part
          ),
        )}
      </pre>
      {(parts.length > 1 || text.length > LONG) && (
        <figcaption className="mt-1 text-xs text-muted">
          {parts.length > 1 &&
            'Contains hidden or unusual characters, shown as highlighted codes. '}
          {text.length > LONG &&
            `${text.length.toLocaleString()} characters. Scroll to see them all.`}
        </figcaption>
      )}
    </figure>
  )
}
