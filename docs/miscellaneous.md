# Miscellaneous

## Everyday Git in twenty commands or so
```sh
git help everyday
```

---

## Untrack files without deleting
```sh
git rm --cached <file_path>
```
**Alternatives:**
```sh
git rm --cached -r <directory_path>
```

---

## Don’t consider changes for tracked file.
```sh
git update-index --assume-unchanged <file_name>
```

---

## Check if the change was a part of a release.
```sh
git name-rev --name-only <SHA-1>
```

---

## List ignored files.
```sh
git check-ignore *
```

---

## Count unpacked number of objects and their disk consumption.
```sh
git count-objects --human-readable
```

---

## Prune all unreachable objects from the object database.
```sh
git gc --prune=now --aggressive
```

---

## Instantly browse your working repository in gitweb.
```sh
git instaweb [--local] [--httpd=<httpd>] [--port=<port>] [--browser=<browser>]
```

---

## Find lines matching the pattern (regex or string) in tracked files
```sh
git grep --heading --line-number 'foo bar'
```

---

## Backup untracked files.
```sh
git ls-files --others -i --exclude-standard | xargs zip untracked.zip
```

---

## Send a collection of patches as emails
```sh
# Run from the repository containing the commits to send.
git status --short
git branch --show-current
git diff --cached --stat

# git send-email sends commits, not staged or unstaged changes; commit intended changes first.
# Configure the sender and SMTP transport for this repository (use your mail provider's values).
git config --local user.name "Your Name"
git config --local user.email you@example.com
git config --local sendemail.from you@example.com
git config --local sendemail.smtpServer smtp.example.com
git config --local sendemail.smtpEncryption tls
git config --local sendemail.smtpServerPort 587
git config --local sendemail.smtpUser your-account
# Store/retrieve the SMTP password with a Git credential helper; do not put it in this command.

# Review the commit range, then send it to the maintainer.
git send-email --to=maintainer@example.com topic..main

# Alternatively, send prepared patch files or a directory of patches.
git send-email [<options>] <file|directory>…

# The direct revision-list form above accepts format-patch options as well.
git send-email [<options>] <format-patch options>
```

---

