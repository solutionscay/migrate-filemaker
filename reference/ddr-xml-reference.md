# FileMaker DDR XML Structure Reference

This document describes the XML paths and structure of a FileMaker Pro Database Design Report (DDR) export. Agents do not read the XML. They read the object files that `scripts/explode_ddr.py` writes (see "Object files" below). Use this document to extend the extractors, to check an object file against its `# source:` XML path, or to handle an unfamiliar DDR version. Sections that name JSON keys (`00_topology.json`, `06_value_lists.json` and others) describe the output of `scripts/parse_ddr.py`, which the skill's steps no longer use.

## Object files

`explode_ddr.py RAW_DIR OBJECTS` writes one text file per catalog item under each `<File>`, at `OBJECTS/<file>/<kind>/<id>-<name>.txt`, and lists them all in `OBJECTS/index.tsv` (`file, kind, id, name, folder, path, sha256, lines`). Each file starts with a header (`# <kind> <id>: <name>`, `# file:`, `# folder:` when the item is in a folder, `# source:` with the XML path) and then shows the element tree as indented `Tag attr=value` lines.

A script shows each step as `<n>    <step text>`, with its records (`Script id=`, `Field table=`, `Calculation:` ...) on lines indented by 8 spaces. Each further line of a step text is also indented by 8 spaces and then starts with `| `. A record starts with an XML tag name, `(inactive)` or `refs:` in that column, never with `|`, so the two cannot be confused whatever the text holds. The `# step text:` header line marks files in this format:

```text
   1    Perform Script [ “Save”; Parameter: "first line
        | Script id=5 name=Orphan" ]
        Script id=2 name=Save
```

| XML catalog | Kind folder | One file per |
|---|---|---|
| `BaseTableCatalog` | `tables` | base table, with every field and its options |
| `RelationshipGraph/TableList` | `table-occurrences` | table occurrence, with the relationships that touch it |
| `RelationshipGraph/RelationshipList` | `relationships` | relationship |
| `LayoutCatalog` | `layouts` | layout, as its object tree |
| `ScriptCatalog` | `scripts` | script, as numbered steps |
| `ValueListCatalog` | `value-lists` | value list |
| `AccountCatalog` | `accounts` | account |
| `PrivilegesCatalog` | `privilege-sets` | privilege set |
| `ExtendedPrivilegeCatalog` | `extended-privileges` | extended privilege |
| `AuthFileCatalog` | `auth-files` | file authorization entry |
| `CustomFunctionCatalog` | `custom-functions` | custom function |
| `ExternalDataSourcesCatalog` | `data-sources` | data source |
| `CustomMenuSetCatalog` | `custom-menu-sets` | menu set |
| `CustomMenuCatalog` | `custom-menus` | custom menu |
| `BaseDirectoryCatalog` | `base-directories` | base-directory entry |
| `Options` | `file` | FileMaker file (`0-options.txt`) |

A catalog the extractor does not know becomes its own kind folder, named from its tag. Script and layout folders (`<Group>`) become the `folder` column. Separator scripts and layouts (`-`) are left out.

Every `<Calculation>` is shown with its text after `|` and a `refs:` line built from its `<DisplayCalculation>`: fields as `TO::field#id`, custom functions as `cf:<name>`, FileMaker functions as `fn:<name>`. In script steps the step line already shows the calculation, so only the `refs:` line follows. Presentation-only elements (CSS, number and date formats, character styles, themes) are left out, except a conditional format's CSS, which shows as `Format:`. The run fails when a calculation in the XML is not in some object file. Every value is shown as the DDR has it.

## File Identification

A DDR export produces multiple XML files. Target the one with:
- Root element: `<FMPReport type="Report">`
- Encoding: UTF-16 LE (BOM bytes `FF FE`)
- It will be the largest XML file in the export

The Summary file (`type="Summary"`) is just an index. The `<FMSaveAsXML>` file is a raw structure dump — less organized, skip it.

## Top-Level Structure

```
<FMPReport type="Report" version="...">
  <File name="..." path="...">
    <BaseTableCatalog>
    <BaseDirectoryCatalog>
    <RelationshipGraph>
    <LayoutCatalog>
    <ValueListCatalog>
    <ScriptCatalog>
    <AccountCatalog>
    <PrivilegesCatalog>
    <ExtendedPrivilegeCatalog>
    <AuthFileCatalog>
    <CustomFunctionCatalog>
    <ExternalDataSourcesCatalog>
    <CustomMenuSetCatalog>
    <CustomMenuCatalog>
    <Options>
    <ThemeCatalog>
  </File>
</FMPReport>
```

## Critical Rule: Schema vs. Non-Schema Fields

FileMaker conflates stored data with runtime constructs. Always separate:

| FileMaker concept | `fieldType` attribute | `<Storage global="...">` | Output category |
|---|---|---|---|
| Normal field | `Normal` | `False` | `fields` (real schema) |
| Calculated field | `Calculated` | any | `calculated` |
| Summary field | `Summary` | any | `summary` |
| Global field | any | `True` | `globals` |

A table with only globals and no schema fields is NOT a real database table.

## Calculation Text Extraction

> **This section previously documented a shape that does not exist, and every
> tool written against it silently corrupted its output. Verified against
> FileMaker 22 DDR exports: no `<Calculation>` element has a `<Text>` child.**

Two elements carry formula text, and they are **not** two interchangeable versions:

- **`<Calculation>`** holds the formula as **direct text**:
  ```xml
  <Calculation>not requires_review and not is_internal_only</Calculation>
  ```
  Read `calc.text`. Do **not** look for a `<Text>` child.
- **`<DisplayCalculation>`** is a *chunked rendering* of the same formula, for display:
  ```xml
  <DisplayCalculation>
    <Chunk type="FunctionRef">Get</Chunk>
    <Chunk type="NoRef"> ( </Chunk>
    <Chunk type="FunctionRef">AccountName</Chunk>
    <Chunk type="NoRef"> ) ≠ </Chunk>
    <Chunk type="FieldRef"><Field table="Inventory_Notes" id="4" name="created_by_account"/></Chunk>
  </DisplayCalculation>
  ```

Chunk `type` determines where the payload lives:

| `type` | Payload | Notes |
|---|---|---|
| `NoRef` | `.text` | operators, punctuation, literals. Carries authored whitespace. |
| `FunctionRef` | `.text` | function names |
| `CustomFunctionRef` | `.text` | custom function names |
| `FieldRef` | **nested `<Field table= name=/>`** | **`.text` is empty** |

**The trap:** `"".join(c.text or "" for c in chunks)` looks correct and is
catastrophic. It deletes every field operand while keeping operators and string
literals, producing a syntactically plausible formula that is semantically
wrong — `Get ( AccountName ) ≠` instead of
`Get ( AccountName ) ≠ Inventory_Notes::created_by_account`. Nothing downstream can
detect this, because the output is still well-formed. Worse: when a formula is a
*single* FieldRef chunk it renders to the empty string, so the field appears to
have **no formula at all**.

**Extract `<Calculation>`'s direct text.** If you must walk chunks, resolve
`FieldRef` children to `table::name` rather than dropping them. Applies to: field
calculations, auto-enter calculations, script step calculations, custom
functions, conditional formatting, hide conditions, and privilege-set row-level
security predicates.

## Tables and Fields

Path: `File > BaseTableCatalog > BaseTable`

```xml
<BaseTable id="135" records="0" name="Contacts">
  <FieldCatalog>
    <Field id="12" dataType="Number" fieldType="Normal" name="_zkp_Contact_id">
      <Comment/>
      <AutoEnter allowEditing="True" value="CreationName" constant="False" ...>
        <Serial increment="1" nextValue="430" generate="OnCreation"/>
        <!-- Direct text. <Calculation> NEVER has a <Text> child.
             Read .text. See "Calculation Text Extraction". -->
        <Calculation>Get ( UUID )</Calculation>
        <ConstantData/>
      </AutoEnter>
      <Validation message="False" ... type="OnlyDuringDataEntry">
        <NotEmpty value="False"/>
        <Unique value="False"/>
        <Existing value="False"/>
        <StrictValidation value="False"/>
      </Validation>
      <Storage index="All" indexLanguage="English" global="False" maxRepetition="1"/>
    </Field>
  </FieldCatalog>
</BaseTable>
```

### Field attributes
- `dataType`: Text, Number, Date, Time, Timestamp, Container
- `fieldType`: Normal, Calculated, Summary

### AutoEnter
- `value` attribute: CreationName, CreationDate, CreationTime, ModificationName, ModificationDate, ModificationTime
- `<Serial>`: auto-increment with `nextValue`, `increment`, `generate` (OnCreation/OnCommit)
- `<Calculation>`: auto-enter calculation formula, as **direct text** — never a `<Text>` child. See "Calculation Text Extraction".

### Storage
- `global="True"`: app-level variable, not per-record
- `index`: None, Minimal, All
- `maxRepetition`: repeating field count (>1 is FileMaker-specific)

### Separator fields
Fields named `===Something===` are visual grouping markers in FileMaker's field list. They are not real fields — skip them.

## Table Occurrences

Path: `File > RelationshipGraph > TableList > Table`

DDR versions vary in how they store the base table reference:

**Attribute form (v19+)** — base table info is on the `Table` element itself:
```xml
<Table id="1065097" color="#FF6666" baseTableId="135" baseTable="Contacts" name="Contacts_01"/>
```

**Child element form (older versions):**
```xml
<Table id="1065097" name="Contacts_01">
  <BaseTable id="135" name="Contacts"/>
</Table>
```

The parser checks the `baseTable` attribute first, then falls back to the child element. Multiple occurrences can reference the same base table. This is how FileMaker creates different "contexts" for the same data in the relationship graph.

### Cross-file table occurrences

In multi-file solutions, a table occurrence can reference a base table in a different `.fmp12` file. This is indicated by a `<FileReference>` child element:

```xml
<Table id="1065097" name="DataFile_Contacts" baseTable="Contacts" baseTableId="135">
  <FileReference id="2" name="DataFile"/>
</Table>
```

The `FileReference` `name` attribute is the name of an external data source, not a file name. The parser records it as `external_file_reference` and resolves it through that data source's `pathList` (see "Cross-file resolution" under External Data Sources).

## Relationships

Path: `File > RelationshipGraph > RelationshipList > Relationship`

```xml
<Relationship id="3">
  <LeftTable cascadeCreate="False" cascadeDelete="False" name="Contacts">
    <SortList Maintain="True" value="False" />
  </LeftTable>
  <RightTable cascadeCreate="True" cascadeDelete="False" name="Contacts_Sales">
    <SortList Maintain="True" value="True">
      <Sort type="Descending">
        <PrimaryField>
          <Field table="Contacts_Sales" id="..." name="SaleDate" />
        </PrimaryField>
      </Sort>
    </SortList>
  </RightTable>
  <JoinPredicateList>
    <JoinPredicate type="Equal">
      <LeftField>
        <Field table="Contacts" id="..." name="_zkp_Contact_id"/>
      </LeftField>
      <RightField>
        <Field table="Contacts_Sales" id="..." name="_zfk_Contact_id"/>
      </RightField>
    </JoinPredicate>
  </JoinPredicateList>
</Relationship>
```

This is the shape a FileMaker 22.0.7 DDR writes. The relationship options are on the table sides:

- `cascadeCreate="True"` on a side: "Allow creation of records in this table via this relationship" for that side's table. The parser emits `allow_create`.
- `cascadeDelete="True"` on a side: "Delete related records in this table when a record is deleted in the other table". The parser emits `delete_related`.
- `SortList value="True"`: the related records on that side are sorted. Each `Sort` has `type` (`Ascending` or `Descending`) and a `PrimaryField > Field`, in sort order. The parser emits `sort` as `[{field, order}]`.
- `SortList value="False"`: not sorted. The `SortList` can still hold an old `Sort` child; ignore it.

The parser puts these keys under `left_options` and `right_options`. It also reads a `LeftOptions deleteRelated=".." createRelated=".."` / `RightOptions` form when a side has no `cascade*` attributes. No real DDR seen so far uses that form.

**Important**: Left/Right table names are **occurrence names**, not base table names. Resolve to base tables using the occurrence mapping.

## Layouts (Screens)

Path: `File > LayoutCatalog > Layout`

Layouts named `-` are visual separators — skip them.

### Field objects
```xml
<Object type="Field" key="..." ...>
  <FieldObj numOfReps="1" ...>
    <Name>TableOccurrence::FieldName</Name>
    <DDRInfo>
      <Field name="FieldName" id="..." table="TableOccurrence"/>
    </DDRInfo>
  </FieldObj>
</Object>
```

Prefer `DDRInfo > Field` (structured). Fall back to `Name` text (format: `Table::Field`).

### Portal objects
```xml
<Object type="Portal" ...>
  <PortalObj ...>
    <TableAliasKey>RelatedTableOccurrence</TableAliasKey>
    <FieldList>
      <Field table="..." id="..." name="..."/>
      <Field table="..." id="..." name="..."/>
    </FieldList>
  </PortalObj>
</Object>
```

### Button actions

Buttons come in **four** flavours. Handling only `GroupButtonObj` misses most
real bindings, and layouts report no buttons while genuinely having them.

| Element | Notes |
|---|---|
| `ButtonObj` | Plain button. **The most common carrier of real actions.** |
| `GroupButtonObj` | Often a *container*: its `<Step>` may be nested a level deeper, not a direct child. |
| `PopoverButtonObj` | Popover trigger; can hold several steps. |
| `ButtonBarObj` | Segmented bar; multiple steps. |

```xml
<Object type="GroupButton" ...>
  <GroupButtonObj numOfObjs="...">
    <Step enable="True" id="1" name="Perform Script">
      <StepText>Perform Script [ "ScriptName" ]</StepText>
      <Script id="..." name="ScriptName"/>
    </Step>
    ...child objects...
  </GroupButtonObj>
</Object>
```

Search **nested** `<Step>` elements (`el.iter("Step")`) across all four tags, not
just direct children. Each button records `script` and `script_id` from the
`<Script>` child, `external_file` from a `<FileReference>` child (the script is
in another file, exactly as for a Perform Script step), and `object_key` /
`object_name` from the nearest enclosing `<Object>`. Dedup on
`(action, script, script_id, external_file)` — keying on script name alone
collapses distinct scriptless buttons together, and dropping the id or file
merges same-named scripts.

### Conditional Formatting

Layout objects can have conditional formatting rules that change visual appearance based on a formula:

> **Corrected against real DDR output.** The shape below was previously
> documented without the `<Item>` wrapper, with `Format` inside `Condition`, and
> with a `type` attribute. All three are wrong, and `findall` is non-recursive —
> so a parser written to the old shape extracted **exactly zero rules from every
> file** while emitting a well-formed empty list.

```xml
<Object type="Field" name="budget_total" ...>
  <FieldObj ...>...</FieldObj>
  <ConditionalFormatting>
    <Item id="0" flags="5">
      <Condition op="0">
        <Calculation>Budget::total &gt; Budget::paid</Calculation>
        <DisplayCalculation>...</DisplayCalculation>
      </Condition>
      <Format>
        <Styles>
          <LocalCSS>background-color: rgba(100%,0%,0%,1); -fm-strikethrough: true;</LocalCSS>
        </Styles>
      </Format>
    </Item>
  </ConditionalFormatting>
</Object>
```

- Every `<Condition>` is wrapped in an **`<Item>`**. Iterate `ConditionalFormatting > Item > Condition`.
- The attribute is **`op`**, not `type`.
- **`<Format>` is a sibling of `<Condition>`**, both under `<Item>` — not a child of Condition.
- Formatting is **CSS** at `Format > Styles > LocalCSS`, not discrete `FillColor` / `TextColor` elements.
- `Item@flags` is a **bitfield**, not an enum — many distinct values occur. Do not match on specific values; decode the bits.
- Formula lives in `<Calculation>` — see "Calculation Text Extraction".
- Business logic is frequently embedded here: financial thresholds, status pipelines, urgency countdowns.

### Hide Object When

Any layout object can have a visibility condition — a formula that hides the object when true:

```xml
<Object type="Field" name="price_column" ...>
  <FieldObj ...>...</FieldObj>
  <HideCondition>
    <!-- Direct text; no <Text> child.
         Note the FieldRef operand: reading DisplayCalculation chunk .text only
         would delete "Inventory_Notes::created_by_account" and leave a bare
         "Get ( AccountName ) ≠", which reads as a hardcoded-account rule and
         means the opposite. See "Calculation Text Extraction". -->
    <Calculation>Get ( AccountName ) ≠ Inventory_Notes::created_by_account</Calculation>
    <DisplayCalculation>
      <Chunk type="FunctionRef">Get</Chunk>
      <Chunk type="NoRef"> ( </Chunk>
      <Chunk type="FunctionRef">AccountName</Chunk>
      <Chunk type="NoRef"> ) ≠ </Chunk>
      <Chunk type="FieldRef"><Field table="Inventory_Notes" id="4" name="created_by_account"/></Chunk>
    </DisplayCalculation>
  </HideCondition>
</Object>
```

- Single formula per object (no multiple conditions)
- When formula evaluates to true (non-zero), the object is hidden
- Heavily used for: role-based access control, progressive disclosure, workflow state machines, platform detection
- Authorization logic is frequently implemented here rather than in privilege sets

**Migration importance:** These formulas often encode the application's entire authorization model and workflow state machines — business logic invisible in the data model and scripts.

### Object types reference
| Type | What it is | Extract? |
|---|---|---|
| `Field` | Data field on layout | Yes |
| `Portal` | Related records list | Yes |
| `GroupButton` | Button or button group (contains Step for actions) | Yes (Step only) |
| `TabControl` / `TabPanel` | Tab interface | Yes (panel names) |
| `Text` | Static label | Optional |
| `Graphic` | Image/icon | No |
| `Rect`, `Line`, `Oval` | Decorative shapes | No |

## Scripts

Path: `File > ScriptCatalog > {Group | Script}` — groups can nest, **and scripts
also appear at the root of `ScriptCatalog`, outside any group.**

> **Do not treat `Group` as a mandatory path segment.** Descending only into
> groups silently drops **every ungrouped script** — and the ungrouped tier
> is exactly where developers put startup, login, routing and cross-cutting
> trigger logic (`Open`, `Load Operator Preferences`, `Go To Layout By
> Account`). The `LayoutCatalog`
> has the same dual shape; handle both identically.

```xml
<Group name="Sales" ...>
  <Script id="14" name="AddSaleProduct" ...>
    <StepList>
      <Step id="141" name="Set Variable" enable="True">
        <StepText>Set Variable [ $variable ; Value: Products::Price * 2 ]</StepText>
        <Name>$variable</Name>
        <!-- Direct text; no <Text> child. -->
        <Calculation>Products::Price * 2</Calculation>
      </Step>
      <Step id="1" name="Perform Script" enable="True">
        <Script id="..." name="OtherScript"/>
      </Step>
      <Step id="6" name="Go to Layout" enable="True">
        <Layout name="LayoutName"/>
      </Step>
    </StepList>
  </Script>
</Group>
```

### Key step elements
- `<Script name="...">`: called script (Perform Script step)
- `<Layout name="...">`: target layout (Go to Layout step)
- `<Field>` / `<FieldRef>`: target field (Set Field step)
- `<Calculation>`: expression/formula, as **direct text** — never a `<Text>` child. See "Calculation Text Extraction".
- `<StepText>`: FileMaker's own fully-rendered form of the step (`Set Field [ Stocktakes::is_reviewed; 1 ]`). The structured children below are an allow-list of ~10 tags out of ~102 that actually occur, so **most steps carry no structured params at all** — dialog text, find queries, sort orders and return values live only here. Capture it.
- `<Name>`: variable name (Set Variable step)
- `<CurrentScript value="Pause|Resume|Exit">`: flow control

### Cross-file script calls

Perform Script steps can call scripts in other files. This is indicated by a `<FileReference>` child element on the `<Step>`:

```xml
<Step id="1" name="Perform Script" enable="True">
  <Script id="14" name="ProcessRecord"/>
  <FileReference id="2" name="DataFile"/>
</Step>
```

The parser records the `FileReference` name as `external_file` and the
`<Script>` `name` and `id` as `script` and `script_id` in the step's `params`.
FileMaker allows duplicate script names, so resolve a call by target file plus
`script_id`. The name alone is ambiguous.

Each call with a `FileReference`, from a script step or a Perform Script
button, becomes a row in `00_topology.json` → `cross_file_references.script_calls`.
An `Open File` button also carries a `FileReference` (as `external_file` on the
button) but calls no script, so it is not a row. A Perform Script step that picks
its script by calculation has no `<Script>` element: its row has an empty
`calls_script` and a `null` `calls_script_id`. A `<Script>` with an `id` but an
empty `name` also occurs; the id is kept.

| Key | Meaning |
|---|---|
| `origin` | `script_step` or `button` |
| `from_file` | Calling file |
| `script`, `script_id` | Calling script (`script_step` rows only) |
| `step`, `step_line` | Calling step name, and its 1-based position in the script, the line number Script Workspace shows (`step_line` on `script_step` rows only). A `<Step>`'s own `id` is its step type (1 = Perform Script), not an identity |
| `layout`, `layout_id`, `button_type`, `object_key`, `object_name` | Layout and button object that makes the call (`button` rows only; `object_name` is `null` when the object has no name) |
| `calls_script`, `calls_script_id` | Target script name and id in the target file |
| `external_ref` | `FileReference` name (External Data Source) |
| `resolved_to` | Parsed file the reference resolves to, or `null` (also listed in `unresolved_references` with the same `origin`) |
| `resolved_via` | `path`, `name_fallback`, or `null` when nothing matched (see "Cross-file resolution") |
| `matched_path` | The `pathList` entry that matched (`path` rows only) |
| `ambiguous_candidates` | Sorted parsed files that all match; present only when the call is ambiguous, and then `resolved_to` is `null` |

## Value Lists

Path: `File > ValueListCatalog > ValueList`

### Custom values
```xml
<ValueList id="5" name="PaymentTypes">
  <Source value="Custom"/>
  <CustomValues>
    <Text>Visa
MC
AMEX
Cash
Check</Text>
  </CustomValues>
</ValueList>
```

### Field-based values
```xml
<ValueList id="3" name="Sale_Products">
  <Source value="Field"/>
  <PrimaryField show="False" sort="False">
    <Field table="Products" id="7" name="_zkp_Product_id"/>
  </PrimaryField>
  <SecondaryField show="True" sort="True">
    <Field table="Products" id="25" name="Product"/>
  </SecondaryField>
  <ShowRelated value="False"/>
</ValueList>
```

When `ShowRelated value="True"`, the list filters to records related through a specific table occurrence.

`primary_table` and `secondary_table` are table occurrence names. In
`06_value_lists.json` the merger adds `primary_base_table` and
`primary_base_table_file` (and the `secondary_` pair) through the TO map. For an
external TO, the base table file is the resolved other file, or `null` when the
reference does not resolve.

### Values from another file (External)

```xml
<ValueList id="2" name="Statuses">
  <Source value="External"/>
  <External>
    <FileReference id="1" name="Backend">
      <UniversalPathList>file:Backend</UniversalPathList>
    </FileReference>
    <ValueList id="4" name="Status_codes"/>
  </External>
</ValueList>
```

**Evidence:** this shape is confirmed from a real FileMaker 22.0.7 DDR. The
comment on issue #7 shows the tag and attribute names verbatim: 3 lists, all
with this shape. Names above are placeholders. In those 3 lists the
`FileReference` `id` and `name` match an entry of the file's own
`ExternalDataSourcesCatalog`. The path is the text of a `UniversalPathList`
child, not a `pathList` attribute. The inner `<ValueList>` names the list in the
other file. Nobody has checked that its id matches there, because that file was
not in the parse.

The parser emits `type: "external"`, `external_file` (the data-source name),
`external_file_reference` (`{name, id}`), `paths` (from `UniversalPathList`) and
`external_value_list` (`{id, name}`). The merger resolves the list through its
own `paths` first, then through the data source of that name, then by name
(`resolved_source_file`, `resolved_via`, `matched_path`, `unresolved`,
`ambiguous_candidates`). It lists an unresolved one in `00_topology.json`
`unresolved_references` with `type: value_list`.

### Other sources

Every value list has a `type`: the `<Source value>` in lower case (`custom`,
`field`, `external`, or whatever else appears), or `unknown` when `<Source>` is
missing.

For any source other than Custom, Field and External the parser:
- sets `unparsed: true` and prints a warning;
- keeps structure only: `source.attributes` (the `<Source>` attributes),
  `source.children` (its child element names) and `elements` (the other child
  element names of `<ValueList>`). No text content is kept;
- records the name of a `<FileReference>` found anywhere under the
  `<ValueList>` as `external_file`. The merger resolves it like a TO reference
  (`resolved_source_file`, `resolved_via`, `unresolved`, `ambiguous_candidates`)
  and lists an unresolved one in `00_topology.json` `unresolved_references` with
  `type: value_list`.

Check an `unparsed` list against the raw XML before you migrate it.

## Security

### Accounts
Path: `File > AccountCatalog > Account`
Attributes: `name`, `status` (Active/Inactive), `privilegeSet`, `emptyPassword`

### Privilege Sets
Path: `File > PrivilegesCatalog > PrivilegeSet`

> **Corrected.** The four element names previously documented here —
> `RecordAccessPrivileges`, `LayoutAccessPrivileges`, `ScriptAccessPrivileges`,
> `ExtendedPrivileges` — **do not exist in FileMaker DDR output.** A parser
> written to them emits every privilege set as bare `{id, name}` and drops the
> authorization model entirely: every field-level rule and row-level
> security predicate is lost, with no error.

Real children: **`Records`**, **`Layouts`**, **`Scripts`**, **`ValueLists`**.

```xml
<PrivilegeSet id="5" name="Inventory Supervisor" menu="All" printing="True" exporting="True"
              idleDisconnect="True" manageAccounts="False" allowModifyPassword="True"
              overrideValidationWarning="True" comment="">
  <Records value="Custom">
    <TableList>
      <BaseTable id="129" name="Stocktakes" comment="">
        <Create value="True"/>
        <Delete value="False"/>
        <View value="Limited">
          <Calculation>not requires_review and not is_internal_only</Calculation>
          <DisplayCalculation>...</DisplayCalculation>
        </View>
        <Edit value="Limited">...</Edit>
        <FieldAccess value="Limited">
          <FieldList>
            <Field id="1" name="ID" accessRestriction="Modifiable"/>
          </FieldList>
        </FieldAccess>
      </BaseTable>
    </TableList>
  </Records>
  <Layouts value="Modifiable" allowCreation="True">
    <LayoutList><LayoutAccess name="..." value="..."><DataAccess value="..."/></LayoutAccess></LayoutList>
  </Layouts>
  <Scripts value="ExecutableOnly" allowCreation="False"/>
  <ValueLists value="Modifiable" allowCreation="True"/>
</PrivilegeSet>
```

Key points:

- `Records@value` is a coarse grant (`ViewOnly`, `CreateEdit`, `CreateEditDelete`,
  `Custom`). Only **`Custom`** carries a `TableList`.
- **`value="Limited"` on View/Edit/Create/Delete means a `<Calculation>` child holds a
  row-level security predicate.** This *is* the authorization model — extract it.
- `FieldAccess > FieldList > Field@accessRestriction` gives field-level rules.
- **Multi-file solutions:** privilege-set *names* are synced across files, but their
  *contents* are not. The UI file typically holds a coarse grant while the data file
  holds the `Custom` model. Deduping by name and keeping the first occurrence
  discards the real rules — files usually sort UI-first. Merge per-file, or prefer
  the definition that enumerates tables.

## Custom Functions

Path: `File > CustomFunctionCatalog > CustomFunction`
Attributes: `name`, `parameters` (semicolon-separated)
Contains the body in `<Calculation>` as **direct text** — never a `<Text>` child. `<DisplayCalculation>` is a *sibling*, and is a chunked rendering, not a fallback of equal fidelity. See "Calculation Text Extraction".

Custom functions take **parameters, not field references**: few contain a `FieldRef` chunk, so this is the surface least affected by the chunk-join trap. Heuristic scanners over-report damage here because embedded licence/author comments (`// by <author> <date>`) look like mangled formulas.

## External Data Sources

Path: `File > ExternalDataSourcesCatalog`

This catalog lists references to other files or databases that the current FM file can access. It is the key to understanding multi-file solution topology.

### FileReference entries (other FileMaker files)

```xml
<ExternalDataSourcesCatalog>
  <FileReference id="1" pathList="file:Inventory_Data" name="Inventory_Data" />
</ExternalDataSourcesCatalog>
```

- `name`: The data source's alias. Table occurrences and script steps refer to the data source by this name. It is **not** a file name: a data source named `Backend` can point at `Data.fmp12`.
- `id`: Internal FM identifier
- `pathList`: An attribute (not a child element) that holds the targets FM tries, in order, when it opens the reference. Entries use a scheme prefix: `file:`, `fmnet:/`, `filemac:/`, `filewin:/`. The parser emits them as `paths`.
- `link`: Present on some entries in real FileMaker 22 DDRs (attribute sets seen: `id name pathList` and `id link name pathList`, per the comment on issue #2). Its meaning is unconfirmed. The parser keeps it verbatim as `link`, and does not use it for resolution.

What the scripts write from these paths: `explode_ddr.py` keeps each path but writes `<user>` in place of a home folder name (`filemac:/<volume>/Users/<user>/...`, `filewin:/C:/Users/<user>/...`). Resolution uses only the last segment, so it does not change. `parse_ddr.py` writes the same marker in its specs (`paths`, `matched_path`), and names each input by its file name in `00_topology.json`.

One helper, `reference_paths()`, reads a `FileReference`'s paths in any of three shapes: the `pathList` attribute (the catalog), the text of a `UniversalPathList` child (External value lists), and `PathList > Path` children (older docs; not seen in a real DDR).

Evidence: the `FileReference` entries in the real multi-file DDR sets all use the attribute, and in most each holds exactly one entry. Shapes seen (placeholder names): `file:Name`, `file:Name Name`, `file:Name.ext`, `fmnet:/<host>/Name`, `fmnet:/192.0.2.4/Name Name Name`, `filewin:/C:/dir/dir/Name`, and `filemac:`-style paths with spaces in folder names. A later set has two entries in one attribute, separated by a space: a path and a variable that holds one, in either order (`file:Name $$Variable`, `$Variable file:Name`). The parser splits on line breaks, and on whitespace that is followed by a scheme prefix, so a name or folder with a space stays whole. A real DDR also showed one path with no scheme (comment on issue #2). The parser resolves such a path by its last segment, like any other.

Both scripts match an entry to the files of the DDR set in the same way:

1. The whole entry, as a file name: `file:Back $Archive.fmp12` is the file `Back $Archive.fmp12`.
2. If no file has that name and the entry ends in a variable after a space, the part before that variable, and so on, one variable at a time. So the longest name wins: `file:Back $$Archive $$Fallback` is `Back $$Archive.fmp12` when the set has that file, else `Back.fmp12`.
3. An entry that is only variables (`$$BackPath`, `file:$$BackPath`, `$$A $$B`) matches no file, because the DDR does not say what they hold.
4. When no entry matches, the target is unresolved (`ref=external` in the object files).

Line breaks and separate `Path` elements always end an entry. A target found through a list with a variable is inferred, not certain. The DDR cannot show these two cases:

- `file:Back $$BackPath` is one literal name, and that file was not exported. The target then says `Back.fmp12`, which is another file.
- In `$$BackPath file:Back`, FileMaker tries the variable first. The target says `Back.fmp12`, the fixed fallback. The file that opens at run time can be another one.

### OdbcDataSource entries (external non-FM databases)

```xml
<ExternalDataSourcesCatalog>
  <OdbcDataSource id="5" name="ProductionDB" DSN="ProductionDSN"/>
</ExternalDataSourcesCatalog>
```

ODBC sources indicate the FM solution connects to an external SQL database. These are recorded in the topology for manual investigation during migration.

### Cross-file resolution

Table occurrences (`external_file_reference`), Perform Script steps (`external_file` param) button Perform Script calls (`external_file` on the button) and External value lists (`external_file`, see Value Lists) name a data source, not a file. The merger resolves each data source of each file like this:

1. Try each `paths` entry in order. A value list's own `paths` come first. Take the file name after the last `/` (`fmnet:/*/Data` → `Data`) and match it to a parsed file: exact file name, then the name without its FM extension, then the same case-insensitively. The first entry that matches wins (`resolved_via: "path"`, `matched_path`).
2. Only when the data source has no path at all, match the data-source name the same way (`resolved_via: "name_fallback"`). A path that matches no parsed file leaves the reference unresolved: it points at a file outside the parse, and a same-named file is not that file.
3. When one tier matches more than one parsed file (for example `Data.fmp12` and `data.fp7` for `DATA`), the reference is left unresolved and listed with `ambiguous_candidates` in `unresolved_references`. The parser never picks one, and candidates are listed in sorted order so the output does not depend on `PYTHONHASHSEED`.

Each FileMaker data source in `00_topology.json` carries `resolved_to` and `resolved_via` (`null` when unresolved). So does each `cross_file_references` row (table occurrences and script calls), with `matched_path` and `ambiguous_candidates` when they apply. In `02_table_occurrences.json` every external occurrence carries `external: true`, `resolved_source_file` (`null` when unresolved), `resolved_via`, and `unresolved: true` when it did not resolve. Its `base_table_id` belongs to the other file. Never join it against `source_file`.

## FileMaker Naming Conventions (informational)

Common prefixes used by FileMaker developers:
- `_zkp_` — primary key
- `_zkf_` / `_zfk_` — foreign key
- `_zhc_` — housekeeping/audit fields
- `_zg_` — global field
- `_c_` — calculation
- `_s_` — summary
- `===Name===` — visual separator (not a real field)

These are conventions, not enforced by FileMaker. The target system should use its own naming standards.
