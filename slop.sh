#!/bin/sh
# Usage: sh slop.sh src README.md
found=0
PATHS="$*"
check() {
  if rg -n --pcre2 "$2" $PATHS; then echo "FOUND: $1"; echo; found=1; fi
}
check "gradient, blur or purple" '(indigo|violet|purple|fuchsia)-\d|gradient|bg-clip-text|backdrop-blur'
check "oversized corners or shadows" 'rounded-(xl|2xl|3xl|full)|shadow-(md|lg|xl|2xl)'
check "all-caps labels" 'uppercase|tracking-wide'
check "emoji" '\p{Emoji_Presentation}'
check "sales words" '(?i)\b(seamless|unlock|supercharge|elevate|empower|effortless|cutting-edge|revolutioni[sz]e)\w*'
check "placeholder data" 'John Doe|Jane Doe|Sarah Johnson|example\.com|12,345|(?i)lorem ipsum'
exit $found
