# Shared by the exploit and check scripts. Sets BODY and CODE from one request.
request() { # usage: request <curl args...>
  local out
  out=$(curl -s -m 5 -w '\n%{http_code}' "$@") || exit 2   # no answer: cannot tell
  CODE=${out##*$'\n'}
  BODY=${out%$'\n'*}
  [ "$CODE" -ge 500 ] && exit 2                             # server error: cannot tell
  return 0
}
