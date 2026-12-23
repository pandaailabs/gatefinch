//! Conservative variants for multi-term lookups. A variant cannot select a tool alone.

fn singular(s: &str) -> &str {
    if s.len() > 3 && !s.ends_with("us") && !s.ends_with("ss") {
        s.strip_suffix('s').unwrap_or(s)
    } else {
        s
    }
}

fn ies_plural(single: &str, plural: &str) -> bool {
    single
        .strip_suffix('y')
        .is_some_and(|head| !head.is_empty() && plural.strip_suffix("ies") == Some(head))
}

fn participle(word: &str) -> Option<&str> {
    let base = word
        .strip_suffix("ed")
        .or_else(|| word.strip_suffix("ing"))?;
    (base.len() >= 4 && base.bytes().all(|c| c.is_ascii_lowercase())).then_some(base)
}

pub(super) fn literal(text: &str, word: &str) -> bool {
    // Apply the same boundaries to the edges of a phrase as to individual
    // terms. Otherwise "ci status" still matches "pci status" before scoring.
    let boundary = |s: &str| (1..=3).contains(&s.len()) || participle(s).is_some();
    let mut parts = word.split(|c: char| !c.is_ascii_alphanumeric());
    let first = parts.next().unwrap_or_default();
    let left = boundary(first);
    let right = boundary(parts.next_back().unwrap_or(first));
    if !left && !right {
        return text.contains(word);
    }
    let bytes = text.as_bytes();
    text.match_indices(word).any(|(i, _)| {
        (!left || i == 0 || !bytes[i - 1].is_ascii_alphanumeric())
            && (!right
                || !bytes
                    .get(i + word.len())
                    .is_some_and(u8::is_ascii_alphanumeric))
    })
}

pub(super) fn by_name(name: &str, word: &str) -> bool {
    literal(name, word)
        || name.split(['.', '_', '-']).any(|part| {
            singular(part) == singular(word)
                || ies_plural(part, word)
                || ies_plural(word, part)
                || (matches!(word, "details" | "detail" | "lookup" | "详情")
                    && matches!(part, "get" | "read" | "lookup"))
        })
}

/// Exact names and complete aliases have already been handled by the caller.
/// Keep source browsing, but require a whole operation for qualified searches.
pub(super) fn explicit_write(name: &str, aliases: &[String], query: &str) -> bool {
    let Some((source, operation)) = name.split_once('.') else {
        return false;
    };
    if query == source || query == operation {
        return true;
    }
    let Some((resource, action)) = query.split_once(char::is_whitespace) else {
        return false;
    };
    let action = action.trim_start();
    let han = |s: &str| s.chars().nth(1).is_some() && s.chars().all(|c| ('一'..='鿿').contains(&c));
    // An operator may declare a complete Chinese phrase without a space.
    if han(resource)
        && han(action)
        && aliases.iter().any(|a| {
            a.strip_prefix(resource) == Some(action) || a.strip_prefix(action) == Some(resource)
        })
    {
        return true;
    }
    let named = |term: &str| term == operation || aliases.iter().any(|a| a == term);
    if named(resource) && action == source {
        return true;
    }
    named(action)
        && (resource == source
            || aliases.iter().any(|a| {
                a.strip_prefix(resource).is_some_and(|rest| {
                    rest.starts_with(char::is_whitespace) || (han(resource) && han(rest))
                })
            }))
}

pub(super) fn variant(name: &str, aliases: &[String], word: &str) -> bool {
    // Only compare a whole inflected stem to a declared action, never a substring.
    if let Some(root) = participle(word) {
        let matches = |action: &str| {
            let action = singular(action);
            action == root || action.strip_suffix('e') == Some(root)
        };
        return name
            .split_once('.')
            .is_some_and(|(_, action)| action.split(['_', '-']).any(matches))
            || aliases.iter().any(|alias| matches(alias));
    }
    // A role noun ending is interchangeable only for the same configured root.
    // This preserves the operator's vocabulary and avoids matching arbitrary bigrams.
    if let Some(base) = word.strip_suffix(['人', '者'])
        && base.chars().nth(1).is_some()
        && base.chars().all(|c| ('一'..='鿿').contains(&c))
    {
        return aliases
            .iter()
            .any(|a| a.strip_suffix(['人', '者']) == Some(base));
    }
    false
}
