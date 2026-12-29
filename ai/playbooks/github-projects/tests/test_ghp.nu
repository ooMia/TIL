use ../scripts/ghp.nu *
use std/assert

# Only the temporary directory is on PATH. Never fall back to authenticated gh.
const stub = r#'
def --wrapped main [...args: string] {
    $args | to json -r | $"($in)\n" | save -a calls
    let cmd = $args.1
    let state = (open state.json)
    let result = match $cmd {
        view => { {id: PVT_test} }
        field-list => { {fields: $state.fields, totalCount: ($state.fields | length)} }
        item-list => {
            let limit = ($args | skip until {|a| $a == '--limit' } | get 1 | into int)
            {items: ($state.items | first $limit), totalCount: ($state.items | length)}
        }
        item-create | item-add => {
            let title = $args.6
            let content = if $cmd == item-create { {type: DraftIssue, title: $title} } else {
                {type: Issue, title: sample, url: $title}
            }
            let item = {id: PVTI_new, content: $content}
            $state | update items ($state.items | append $item) | save -f state.json
            $item
        }
        field-create | item-edit | item-delete => { {} }
        _ => { error make {msg: 'unexpected command'} }
    }
    $result | to json -r
}
'#

def calls [cmd: string] {
    open --raw calls | lines | each { from json } | where {|args| $args.1 == $cmd }
}

def rejects [action: closure, expected: string] {
    let message = try { do $action | ignore; '' } catch {|err| $err.msg }
    assert ($message | str contains $expected) $"Expected ($expected), got ($message)"
}

def run-tests [] {
    let executable = $nu.current-exe
    $stub | save stub.nu
    if $nu.os-info.name == 'windows' {
        $'@"($executable)" -n stub.nu %*' | save gh.cmd
    } else {
        $"#!/bin/sh\nexec \"($executable)\" -n stub.nu \"\$@\"\n" | save gh
        ^chmod +x gh
    }
    $env.PATH = [$env.PWD]
    let fields = [
        {name: WorkID, type: ProjectV2Field, id: PVTF_work}
        {name: Track, type: ProjectV2SingleSelectField, id: PVTSSF_track, options: [{name: Core, id: core_id}]}
    ]
    {fields: $fields, items: []} | save state.json
    assert equal (ghp ensure-fields 1 demo) [Agent]
    assert equal (calls field-create | length) 1
    assert equal (calls field-create | first | get 6) Agent
    rejects { ghp upsert-draft 1 demo sample --fields {Repo: x} } 'Reserved field'
    rejects { ghp upsert-draft 1 demo sample --fields {Agent: x} } 'Missing field Agent'
    rejects { ghp upsert-draft 1 demo sample --fields {WorkID: ok, Track: X} } 'Missing option Track=X'
    assert equal (calls item-create | length) 0
    assert equal (calls item-edit | length) 0

    let complete = ($fields | append {name: Agent, type: ProjectV2SingleSelectField, id: PVTSSF_agent})
    {fields: $complete, items: []} | save -f state.json
    assert equal (ghp ensure-fields 1 demo) []
    assert equal (calls field-create | length) 1
    rejects { ghp upsert-draft 1 demo sample --fields {Agent: X} } 'Missing option Agent=X'
    rejects { ghp add-issue 1 demo bad } 'HTTPS issue URL'
    rejects { ghp list 1 demo --limit 0 } 'limit must be positive'
    rejects { ghp remove 1 demo sample --apply --dry-run } 'Choose either'
    {fields: ($fields | update 1.options.0.id null), items: []} | save -f state.json
    rejects { ghp upsert-draft 1 demo sample --fields {Track: Core} } 'option ID for Track'
    assert equal (calls item-create | length) 0
    {fields: $fields, items: []} | save -f state.json

    let url = 'https://example.invalid/team/repo/issues/1'
    ghp add-issue 1 demo $url --fields {WorkID: W1, Track: Core} | ignore
    ghp add-issue 1 demo $"($url)#note" | ignore
    assert equal (calls item-add | length) 1
    assert equal (calls item-edit | first) [project item-edit --id PVTI_new --project-id PVT_test --field-id PVTF_work --text W1 --format json]
    assert equal (calls item-edit | last | last 4) [--single-select-option-id core_id --format json]
    {fields: $fields, items: []} | save -f state.json
    ghp upsert-draft 1 demo 'one draft' | ignore
    ghp upsert-draft 1 demo 'one draft' --fields {Track: Core} | ignore
    assert equal (calls item-create | length) 1
    assert equal (calls item-edit | length) 3
    assert (ghp remove 1 demo 'one draft').dry_run
    assert (ghp remove 1 demo PVTI_new --dry-run).dry_run
    assert equal (calls item-delete | length) 0
    ghp remove 1 demo PVTI_new --apply | ignore
    assert equal (calls item-delete | length) 1
    rejects { ghp remove 1 demo missing --apply } 'Missing item'

    let many = (1..101 | each {|n| {id: $"PVTI_($n)", content: {type: DraftIssue, title: repeated}} })
    {fields: $fields, items: $many} | save -f state.json
    assert equal (ghp list 1 demo | length) 100
    assert equal (ghp list 1 demo --limit 2 | length) 2
    rejects { ghp remove 1 demo repeated --apply } 'Ambiguous'
    rejects { ghp upsert-draft 1 demo repeated } 'Ambiguous'
    assert ('101' in (calls item-list | last))
    assert equal (calls item-create | length) 1
    assert equal (calls item-delete | length) 1
    {fields: $fields, items: [{id: PVTI_bad, content: null}]} | save -f state.json
    rejects { ghp upsert-draft 1 demo missing } 'content type'
    print 'PASS: fields, issue, draft, remove, list'
}

let temp = (mktemp -d)
try {
    do { cd $temp; run-tests }
} catch {|err|
    rm -r $temp
    error make $err.raw
}
rm -r $temp
