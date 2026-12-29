# GitHub Projects v2. Keep command arguments separate, even for free-form titles.
def fail [message: string] { error make {msg: $message} }

def required [value, label: string] {
    if ($value | describe) != 'string' or ($value | str trim | is-empty) {
        fail $"Missing or invalid ($label)"
    }
    $value
}

def project [args: list] {
    let result = (^gh project ...$args --format json | complete)
    if $result.exit_code != 0 { fail $"gh project ($args.0): ($result.stderr | str trim)" }
    if ($result.stdout | str trim | is-empty) { return {} }
    $result.stdout | from json
}

def scope [num: int, owner: string] {
    if $num < 1 { fail 'Project number must be positive' }
    required $owner 'owner' | ignore
    [($num | into string) --owner $owner]
}

# Never infer absence from a truncated response.
def rows [target: list, key: string, --limit: int = 100, --all] {
    if $limit < 1 { fail 'limit must be positive' }
    let cmd = if $key == fields { 'field-list' } else { 'item-list' }
    mut size = $limit
    loop {
        let page = (project [$cmd ...$target --limit ($size | into string)])
        let data = ($page | get -o $key)
        if $data == null { fail $"Missing ($key) in ($cmd)" }
        if not $all { return $data }
        let total = $page.totalCount?
        if ($total | describe) != 'int' { fail $"Missing totalCount in ($cmd)" }
        if ($data | length) == $total { return $data }
        if $total <= $size or $size != $limit { fail $"Incomplete ($cmd), retry before writing" }
        $size = $total
    }
}

def check-name [name: string] {
    if ($name | str trim | str lowercase) in [repo repository] {
        fail $"Reserved field ($name): use built-in Repository"
    }
}

def unique [matches: list, label: string] {
    if ($matches | is-empty) { fail $"Missing ($label)" }
    if ($matches | length) > 1 { fail $"Ambiguous ($label)" }
    $matches | first
}

export def "ghp ensure-fields" [num: int, owner: string,
    --tracks: list<string> = [General]
    --agents: list<string> = [Unassigned]
] {
    let target = (scope $num $owner)
    let existing = (rows $target fields --all)
    let specs = {WorkID: [], Track: $tracks, Agent: $agents}
    let plan = ($specs | transpose name choices | each {|s|
        check-name $s.name
        let found = ($existing | where {|f| $f.name? == $s.name })
        let select = $s.name != 'WorkID'
        if ($found | is-not-empty) {
            let field = (unique $found $"field ($s.name)")
            let expected = if $select { 'ProjectV2SingleSelectField' } else { 'ProjectV2Field' }
            if $field.type? != $expected { fail $"Wrong field type: ($s.name)" }
            return null
        }
        if $select {
            if ($s.choices | is-empty) or ($s.choices | any {|v| ($v | str trim | is-empty) or ($v | str contains ',') }) {
                fail $"Invalid options: ($s.name)"
            }
        }
        $s
    })
    for s in $plan {
        let flags = if $s.name == WorkID { [TEXT] } else {
            [SINGLE_SELECT --single-select-options ($s.choices | str join ',')]
        }
        project [field-create ...$target --name $s.name --data-type ...$flags] | ignore
    }
    $plan | each { $in.name }
}

def items [target: list] {
    rows $target items --all | each {|item|
        let id = (required $item.id? 'item ID')
        let kind = (required $item.content?.type? $"content type for ($id)")
        let title = (required $item.content?.title? $"title for ($id)")
        let url = if $kind == Issue { required $item.content?.url? $"issue URL for ($id)" } else { $item.content?.url? }
        {id: $id, kind: $kind, title: $title, url: $url}
    }
}

def edits [target: list, values: record] {
    if ($values | is-empty) { return [] }
    for name in ($values | columns) { check-name $name }
    let fields = (rows $target fields --all)
    let view = (project [view ...$target])
    let pid = (required $view.id? 'project ID')
    $values | transpose name value | each {|pair|
        let name = $pair.name
        let value = (required $pair.value $"value for ($name)")
        let field = (unique ($fields | where {|f| $f.name? == $name }) $"field ($name)")
        let fid = (required $field.id? $"field ID for ($name)")
        if ($name in [Track Agent]) and $field.type? != 'ProjectV2SingleSelectField' {
            fail $"Expected a single-select field: ($name)"
        }
        if $name == WorkID and $field.type? != 'ProjectV2Field' { fail 'Expected a text field: WorkID' }
        let flags = match $field.type? {
            ProjectV2SingleSelectField => {
                let choices = ($field.options? | default [] | where {|o| $o.name? == $value })
                let choice = (unique $choices $"option ($name)=($value)")
                [--single-select-option-id (required $choice.id? $"option ID for ($name)")]
            }
            ProjectV2Field => { [--text $value] }
            _ => { fail $"Unsupported field type: ($name)" }
        }
        [--project-id $pid --field-id $fid ...$flags]
    }
}

def put [target: list, kind: string, key: string, values: record] {
    required $key $kind | ignore
    let plan = (edits $target $values)
    let matches = (items $target | where {|i|
        $i.kind == $kind and (if $kind == Issue {
            ($i.url | str lowercase) == ($key | str lowercase)
        } else { $i.title == $key })
    })
    let item = if ($matches | is-empty) {
        if $kind == Issue { project [item-add ...$target --url $key] } else {
            project [item-create ...$target --title $key]
        }
    } else { unique $matches $key }
    let id = (required $item.id? 'item ID')
    for args in $plan { project [item-edit --id $id ...$args] | ignore }
    $id
}

export def "ghp add-issue" [num: int, owner: string, url: string, --fields: record = {}] {
    let key = ($url | str replace -r '[?#].*$' '' | str replace -r '/$' '')
    if $key !~ '^https://[^/ ]+/[^/ ]+/[^/ ]+/issues/[1-9][0-9]*$' { fail 'Expected an HTTPS issue URL' }
    put (scope $num $owner) Issue $key $fields
}

export def "ghp upsert-draft" [num: int, owner: string, title: string, --fields: record = {}] {
    put (scope $num $owner) DraftIssue $title $fields
}

export def "ghp remove" [num: int, owner: string, item_id_or_title: string, --dry-run, --apply] {
    if $apply and $dry_run { fail 'Choose either --apply or --dry-run' }
    let target = (scope $num $owner)
    let key = (required $item_id_or_title 'item ID or title')
    let found = (items $target | where {|i| $i.id == $key or $i.title == $key })
    let item = (unique $found $"item ($key)")
    if $apply { project [item-delete ...$target --id $item.id] | ignore }
    $item | insert dry_run (not $apply)
}

export def "ghp list" [num: int, owner: string, --limit: int = 100] {
    rows (scope $num $owner) items --limit $limit | select -o id title repository workID track agent
}
