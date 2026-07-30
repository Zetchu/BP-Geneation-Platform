import * as React from "react"
import { UploadCloud } from "lucide-react"
import { cn } from "../../lib/utils"

export interface DropzoneProps
  extends Omit<React.HTMLAttributes<HTMLDivElement>, "onDrop"> {
  onFiles: (files: File[]) => void
  accept?: string
  multiple?: boolean
  disabled?: boolean
  hint?: string
}

/** Accessible drag-and-drop file zone that also opens the native picker on
 *  click / Enter / Space. Used by the Data Room upload surface. */
export function Dropzone({
  onFiles,
  accept,
  multiple = true,
  disabled = false,
  hint = "Drag files here, or click to browse",
  className,
  children,
  ...props
}: DropzoneProps) {
  const inputRef = React.useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = React.useState(false)

  const handleFiles = (list: FileList | null) => {
    if (!list || list.length === 0) return
    onFiles(Array.from(list))
  }

  return (
    <div
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-disabled={disabled}
      onClick={() => !disabled && inputRef.current?.click()}
      onKeyDown={(e) => {
        if (!disabled && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault()
          inputRef.current?.click()
        }
      }}
      onDragOver={(e) => {
        e.preventDefault()
        if (!disabled) setDragging(true)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault()
        setDragging(false)
        if (!disabled) handleFiles(e.dataTransfer.files)
      }}
      className={cn(
        "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-6 py-8 text-center transition-colors",
        dragging
          ? "border-accent bg-accent-soft"
          : "border-border-strong bg-bg-subtle hover:border-accent hover:bg-accent-soft/40",
        disabled && "cursor-not-allowed opacity-60",
        className
      )}
      {...props}
    >
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={multiple}
        disabled={disabled}
        className="hidden"
        onChange={(e) => {
          handleFiles(e.target.files)
          e.target.value = ""
        }}
      />
      {children ?? (
        <>
          <UploadCloud className="h-6 w-6 text-ink-faint" />
          <span className="text-sm text-ink-muted">{hint}</span>
        </>
      )}
    </div>
  )
}
