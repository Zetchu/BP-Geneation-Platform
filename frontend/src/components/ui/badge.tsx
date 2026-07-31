import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "../../lib/utils"

// Typed wrapper over the `.pill*` component recipes defined in index.css.
// The visibility variants (private/followship/public) are load-bearing —
// never re-color them.
const badgeVariants = cva("pill", {
  variants: {
    variant: {
      neutral: "pill-neutral",
      accent: "pill-accent",
      success: "pill-success",
      warn: "pill-warn",
      danger: "pill-danger",
      info: "pill-info",
      private: "pill-private",
      followship: "pill-followship",
      public: "pill-public",
    },
  },
  defaultVariants: { variant: "neutral" },
})

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />
}

export { badgeVariants }
