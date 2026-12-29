/* AUTO-GENERATED — DO NOT EDIT.
 * 真源：app/backend/v2/registry/（v3 声明式注册表）
 * 生成：python3 scripts/schema_gen.py --write
 * 校验：python3 scripts/schema_gen.py --check
 */

export type PropKind = 'str' | 'str_list' | 'int' | 'bool'
export type FieldGroup = 'business' | 'meta' | 'system'
export type FieldFormat =
  | 'text' | 'markdown' | 'mono' | 'status' | 'bool' | 'int' | 'derived' | 'aliases' | 'page'
export type EntityKind = 'named' | 'record'

export interface StatusSpec {
  values: string[]
  groups: { active: string[]; resolved: string[]; archived: string[] }
}

export interface FieldSpec {
  name: string
  type: PropKind
  label_zh: string
  group: FieldGroup
  long: boolean
  enum: string[] | null
  suggest: string[] | null
  readonly: boolean
  searchable: boolean
  fmt: FieldFormat | ''
  required: boolean
}

export interface EntityType {
  label: string
  prefix: string
  kind: EntityKind
  name_field: string
  key_parts: string[]
  label_zh: string
  color_token: string
  icon: string
  subtitle: string
  list_columns: string[]
  in_nav: boolean
  fields: FieldSpec[]
  status: StatusSpec
}

export interface RelType {
  name: string
  from_labels: string[]
  to_labels: string[]
  label_zh: string
  label_zh_rev: string
  max_out: number | null
  max_in: number | null
  min_out: number | null
  min_in: number | null
  exempt_field: string
  acyclic: boolean
  cycle_override: string
  style_token: string
  generic_write: boolean
}

// ---- v2 兼容导出（frontend-core 现有 import 不需改）----
export const SCHEMA_VERSION = "4.0"

export const ENTITY_LABELS: string[] = [
  "Core",
  "Server",
  "Service",
  "Project",
  "Issue"
]

export const NAME_FIELD: Record<string, string> = {
  "Core": "name",
  "Server": "name",
  "Service": "name",
  "Project": "name",
  "Issue": "name"
}

export const STATUS_ENUMS: Record<string, string[]> = {
  "Core": [
    "active"
  ],
  "Server": [
    "online",
    "offline",
    "archived",
    "limited",
    "unknown"
  ],
  "Service": [
    "running",
    "stopped",
    "archived",
    "unknown"
  ],
  "Project": [
    "active",
    "archived",
    "paused",
    "planned",
    "external"
  ],
  "Issue": [
    "open",
    "fixed",
    "workaround",
    "wontfix",
    "invalid",
    "by_design",
    "unfixed",
    "archived"
  ]
}

export const PROP_TYPES: Record<string, Record<string, PropKind>> = {
  "Core": {
    "name": "str",
    "status": "str",
    "rank": "int",
    "summary": "str",
    "notes": "str",
    "pin_x": "int",
    "pin_y": "int",
    "aliases": "str_list"
  },
  "Server": {
    "name": "str",
    "ip": "str",
    "status": "str",
    "rank": "int",
    "summary": "str",
    "notes": "str",
    "pin_x": "int",
    "pin_y": "int",
    "aliases": "str_list"
  },
  "Service": {
    "name": "str",
    "server_name": "str",
    "port": "int",
    "status": "str",
    "rank": "int",
    "summary": "str",
    "notes": "str",
    "pin_x": "int",
    "pin_y": "int",
    "aliases": "str_list"
  },
  "Project": {
    "name": "str",
    "status": "str",
    "project_kind": "str",
    "rank": "int",
    "summary": "str",
    "notes": "str",
    "pin_x": "int",
    "pin_y": "int",
    "aliases": "str_list"
  },
  "Issue": {
    "name": "str",
    "status": "str",
    "rank": "int",
    "summary": "str",
    "notes": "str",
    "pin_x": "int",
    "pin_y": "int",
    "aliases": "str_list"
  }
}

export const REL_RULES: Record<string, { from: string[]; to: string[] }> = {
  "ORBITS": {
    "from": [
      "Issue",
      "Project",
      "Server",
      "Service"
    ],
    "to": [
      "Core",
      "Issue",
      "Project",
      "Server",
      "Service"
    ]
  },
  "DEPENDS_ON": {
    "from": [
      "Project",
      "Server",
      "Service"
    ],
    "to": [
      "Project",
      "Server",
      "Service"
    ]
  },
  "AFFECTS": {
    "from": [
      "Issue"
    ],
    "to": [
      "Core",
      "Project",
      "Server",
      "Service"
    ]
  },
  "HAS_ASSET": {
    "from": [
      "Core",
      "Issue",
      "Project",
      "Server",
      "Service"
    ],
    "to": [
      "Asset"
    ]
  }
}

export const ASSET_LABEL = "Asset"

export const LIMITS: Record<string, number> = {
  "short": 300,
  "long": 20000,
  "alias_count": 50,
  "alias_len": 200
}

// ---- v3/v4 富声明 ----
export const PROJECT_KINDS: string[] = [
  "deployment",
  "standalone",
  "orchestration",
  "topic",
  "asset"
]

export const ORBIT_RANKS: number[] = [
  0,
  1,
  2,
  3,
  4
]

export const DEFAULT_RANKS: Record<string, number> = {
  "Core": 0,
  "Server": 1,
  "Project": 2,
  "Service": 3,
  "Issue": 4
}

export const ENTITY_KINDS: Record<string, EntityKind> = {
  "Core": "named",
  "Server": "named",
  "Service": "named",
  "Project": "named",
  "Issue": "record"
}

export const RECORD_LABELS: string[] = [
  "Issue"
]

export const FIELD_GROUPS: FieldGroup[] = [
  "business",
  "meta",
  "system"
]

export const LONG_FIELDS: string[] = [
  "notes",
  "summary"
]

export const ENTITY_TYPES: Record<string, EntityType> = {
  "Core": {
    "label": "Core",
    "prefix": "core",
    "kind": "named",
    "name_field": "name",
    "key_parts": [
      "name"
    ],
    "label_zh": "奇点",
    "color_token": "type-core",
    "icon": "core",
    "subtitle": "宇宙中心",
    "list_columns": [
      "name",
      "status"
    ],
    "in_nav": false,
    "fields": [
      {
        "name": "name",
        "type": "str",
        "label_zh": "名称",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "",
        "required": true
      },
      {
        "name": "status",
        "type": "str",
        "label_zh": "状态",
        "group": "business",
        "long": false,
        "enum": [
          "active"
        ],
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "status",
        "required": false
      },
      {
        "name": "rank",
        "type": "int",
        "label_zh": "星级",
        "group": "system",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": true,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "summary",
        "type": "str",
        "label_zh": "摘要",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "notes",
        "type": "str",
        "label_zh": "备注",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "pin_x",
        "type": "int",
        "label_zh": "固定 X 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "pin_y",
        "type": "int",
        "label_zh": "固定 Y 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "aliases",
        "type": "str_list",
        "label_zh": "别名",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "aliases",
        "required": false
      }
    ],
    "status": {
      "values": [
        "active"
      ],
      "groups": {
        "active": [
          "active"
        ],
        "resolved": [],
        "archived": []
      }
    }
  },
  "Server": {
    "label": "Server",
    "prefix": "server",
    "kind": "named",
    "name_field": "name",
    "key_parts": [
      "name"
    ],
    "label_zh": "服务器",
    "color_token": "type-server",
    "icon": "server",
    "subtitle": "{ip}",
    "list_columns": [
      "name",
      "ip",
      "status"
    ],
    "in_nav": true,
    "fields": [
      {
        "name": "name",
        "type": "str",
        "label_zh": "名称",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "",
        "required": true
      },
      {
        "name": "ip",
        "type": "str",
        "label_zh": "IP 地址",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "mono",
        "required": false
      },
      {
        "name": "status",
        "type": "str",
        "label_zh": "状态",
        "group": "business",
        "long": false,
        "enum": [
          "online",
          "offline",
          "archived",
          "limited",
          "unknown"
        ],
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "status",
        "required": false
      },
      {
        "name": "rank",
        "type": "int",
        "label_zh": "星级",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "summary",
        "type": "str",
        "label_zh": "摘要",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "notes",
        "type": "str",
        "label_zh": "备注",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "pin_x",
        "type": "int",
        "label_zh": "固定 X 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "pin_y",
        "type": "int",
        "label_zh": "固定 Y 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "aliases",
        "type": "str_list",
        "label_zh": "别名",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "aliases",
        "required": false
      }
    ],
    "status": {
      "values": [
        "online",
        "offline",
        "archived",
        "limited",
        "unknown"
      ],
      "groups": {
        "active": [
          "online",
          "limited"
        ],
        "resolved": [
          "offline",
          "unknown"
        ],
        "archived": [
          "archived"
        ]
      }
    }
  },
  "Service": {
    "label": "Service",
    "prefix": "service",
    "kind": "named",
    "name_field": "name",
    "key_parts": [
      "server",
      "name",
      "port"
    ],
    "label_zh": "服务",
    "color_token": "type-service",
    "icon": "service",
    "subtitle": "{server_name}:{port}",
    "list_columns": [
      "name",
      "server_name",
      "port",
      "status"
    ],
    "in_nav": true,
    "fields": [
      {
        "name": "name",
        "type": "str",
        "label_zh": "服务名",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "",
        "required": true
      },
      {
        "name": "server_name",
        "type": "str",
        "label_zh": "所属服务器",
        "group": "system",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": true,
        "searchable": false,
        "fmt": "derived",
        "required": false
      },
      {
        "name": "port",
        "type": "int",
        "label_zh": "端口",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "status",
        "type": "str",
        "label_zh": "状态",
        "group": "business",
        "long": false,
        "enum": [
          "running",
          "stopped",
          "archived",
          "unknown"
        ],
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "status",
        "required": false
      },
      {
        "name": "rank",
        "type": "int",
        "label_zh": "星级",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "summary",
        "type": "str",
        "label_zh": "摘要",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "notes",
        "type": "str",
        "label_zh": "备注",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "pin_x",
        "type": "int",
        "label_zh": "固定 X 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "pin_y",
        "type": "int",
        "label_zh": "固定 Y 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "aliases",
        "type": "str_list",
        "label_zh": "别名",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "aliases",
        "required": false
      }
    ],
    "status": {
      "values": [
        "running",
        "stopped",
        "archived",
        "unknown"
      ],
      "groups": {
        "active": [
          "running"
        ],
        "resolved": [
          "stopped",
          "unknown"
        ],
        "archived": [
          "archived"
        ]
      }
    }
  },
  "Project": {
    "label": "Project",
    "prefix": "project",
    "kind": "named",
    "name_field": "name",
    "key_parts": [
      "name"
    ],
    "label_zh": "项目",
    "color_token": "type-project",
    "icon": "project",
    "subtitle": "{project_kind}",
    "list_columns": [
      "name",
      "project_kind",
      "status"
    ],
    "in_nav": true,
    "fields": [
      {
        "name": "name",
        "type": "str",
        "label_zh": "项目名",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "",
        "required": true
      },
      {
        "name": "status",
        "type": "str",
        "label_zh": "状态",
        "group": "business",
        "long": false,
        "enum": [
          "active",
          "archived",
          "paused",
          "planned",
          "external"
        ],
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "status",
        "required": false
      },
      {
        "name": "project_kind",
        "type": "str",
        "label_zh": "项目类型",
        "group": "business",
        "long": false,
        "enum": [
          "deployment",
          "standalone",
          "orchestration",
          "topic",
          "asset"
        ],
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "",
        "required": false
      },
      {
        "name": "rank",
        "type": "int",
        "label_zh": "星级",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "summary",
        "type": "str",
        "label_zh": "摘要",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "notes",
        "type": "str",
        "label_zh": "备注",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "pin_x",
        "type": "int",
        "label_zh": "固定 X 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "pin_y",
        "type": "int",
        "label_zh": "固定 Y 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "aliases",
        "type": "str_list",
        "label_zh": "别名",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "aliases",
        "required": false
      }
    ],
    "status": {
      "values": [
        "active",
        "archived",
        "paused",
        "planned",
        "external"
      ],
      "groups": {
        "active": [
          "active",
          "planned",
          "paused",
          "external"
        ],
        "resolved": [],
        "archived": [
          "archived"
        ]
      }
    }
  },
  "Issue": {
    "label": "Issue",
    "prefix": "issue",
    "kind": "record",
    "name_field": "name",
    "key_parts": [
      "name"
    ],
    "label_zh": "故障",
    "color_token": "type-issue",
    "icon": "issue",
    "subtitle": "{status}",
    "list_columns": [
      "name",
      "status"
    ],
    "in_nav": true,
    "fields": [
      {
        "name": "name",
        "type": "str",
        "label_zh": "名称",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "",
        "required": true
      },
      {
        "name": "status",
        "type": "str",
        "label_zh": "状态",
        "group": "business",
        "long": false,
        "enum": [
          "open",
          "fixed",
          "workaround",
          "wontfix",
          "invalid",
          "by_design",
          "unfixed",
          "archived"
        ],
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "status",
        "required": false
      },
      {
        "name": "rank",
        "type": "int",
        "label_zh": "星级",
        "group": "business",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "summary",
        "type": "str",
        "label_zh": "摘要",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "notes",
        "type": "str",
        "label_zh": "备注",
        "group": "business",
        "long": true,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "markdown",
        "required": false
      },
      {
        "name": "pin_x",
        "type": "int",
        "label_zh": "固定 X 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "pin_y",
        "type": "int",
        "label_zh": "固定 Y 坐标",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": false,
        "fmt": "int",
        "required": false
      },
      {
        "name": "aliases",
        "type": "str_list",
        "label_zh": "别名",
        "group": "meta",
        "long": false,
        "enum": null,
        "suggest": null,
        "readonly": false,
        "searchable": true,
        "fmt": "aliases",
        "required": false
      }
    ],
    "status": {
      "values": [
        "open",
        "fixed",
        "workaround",
        "wontfix",
        "invalid",
        "by_design",
        "unfixed",
        "archived"
      ],
      "groups": {
        "active": [
          "open",
          "unfixed"
        ],
        "resolved": [
          "fixed",
          "workaround",
          "wontfix",
          "invalid",
          "by_design"
        ],
        "archived": [
          "archived"
        ]
      }
    }
  }
}

export const RELATIONS: Record<string, RelType> = {
  "ORBITS": {
    "name": "ORBITS",
    "from_labels": [
      "Server",
      "Project",
      "Service",
      "Issue"
    ],
    "to_labels": [
      "Core",
      "Server",
      "Project",
      "Service",
      "Issue"
    ],
    "label_zh": "围绕",
    "label_zh_rev": "下辖",
    "max_out": 1,
    "max_in": null,
    "min_out": 1,
    "min_in": null,
    "exempt_field": "",
    "acyclic": true,
    "cycle_override": "",
    "style_token": "rel-orbits",
    "generic_write": true
  },
  "DEPENDS_ON": {
    "name": "DEPENDS_ON",
    "from_labels": [
      "Server",
      "Project",
      "Service"
    ],
    "to_labels": [
      "Server",
      "Project",
      "Service"
    ],
    "label_zh": "依赖",
    "label_zh_rev": "被依赖",
    "max_out": null,
    "max_in": null,
    "min_out": null,
    "min_in": null,
    "exempt_field": "",
    "acyclic": true,
    "cycle_override": "cycle_ok",
    "style_token": "rel-depends-on",
    "generic_write": true
  },
  "AFFECTS": {
    "name": "AFFECTS",
    "from_labels": [
      "Issue"
    ],
    "to_labels": [
      "Core",
      "Server",
      "Project",
      "Service"
    ],
    "label_zh": "影响",
    "label_zh_rev": "受影响",
    "max_out": null,
    "max_in": null,
    "min_out": null,
    "min_in": null,
    "exempt_field": "",
    "acyclic": false,
    "cycle_override": "",
    "style_token": "rel-affects",
    "generic_write": true
  },
  "HAS_ASSET": {
    "name": "HAS_ASSET",
    "from_labels": [
      "Core",
      "Server",
      "Service",
      "Project",
      "Issue"
    ],
    "to_labels": [
      "Asset"
    ],
    "label_zh": "附件",
    "label_zh_rev": "附件",
    "max_out": null,
    "max_in": null,
    "min_out": null,
    "min_in": null,
    "exempt_field": "",
    "acyclic": false,
    "cycle_override": "",
    "style_token": "rel-has-asset",
    "generic_write": false
  }
}

export const FIELDS: Record<string, FieldSpec[]> = {
  "Core": [
    {
      "name": "name",
      "type": "str",
      "label_zh": "名称",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "",
      "required": true
    },
    {
      "name": "status",
      "type": "str",
      "label_zh": "状态",
      "group": "business",
      "long": false,
      "enum": [
        "active"
      ],
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "status",
      "required": false
    },
    {
      "name": "rank",
      "type": "int",
      "label_zh": "星级",
      "group": "system",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": true,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "summary",
      "type": "str",
      "label_zh": "摘要",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "notes",
      "type": "str",
      "label_zh": "备注",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "pin_x",
      "type": "int",
      "label_zh": "固定 X 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "pin_y",
      "type": "int",
      "label_zh": "固定 Y 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "aliases",
      "type": "str_list",
      "label_zh": "别名",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "aliases",
      "required": false
    }
  ],
  "Server": [
    {
      "name": "name",
      "type": "str",
      "label_zh": "名称",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "",
      "required": true
    },
    {
      "name": "ip",
      "type": "str",
      "label_zh": "IP 地址",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "mono",
      "required": false
    },
    {
      "name": "status",
      "type": "str",
      "label_zh": "状态",
      "group": "business",
      "long": false,
      "enum": [
        "online",
        "offline",
        "archived",
        "limited",
        "unknown"
      ],
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "status",
      "required": false
    },
    {
      "name": "rank",
      "type": "int",
      "label_zh": "星级",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "summary",
      "type": "str",
      "label_zh": "摘要",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "notes",
      "type": "str",
      "label_zh": "备注",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "pin_x",
      "type": "int",
      "label_zh": "固定 X 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "pin_y",
      "type": "int",
      "label_zh": "固定 Y 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "aliases",
      "type": "str_list",
      "label_zh": "别名",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "aliases",
      "required": false
    }
  ],
  "Service": [
    {
      "name": "name",
      "type": "str",
      "label_zh": "服务名",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "",
      "required": true
    },
    {
      "name": "server_name",
      "type": "str",
      "label_zh": "所属服务器",
      "group": "system",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": true,
      "searchable": false,
      "fmt": "derived",
      "required": false
    },
    {
      "name": "port",
      "type": "int",
      "label_zh": "端口",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "status",
      "type": "str",
      "label_zh": "状态",
      "group": "business",
      "long": false,
      "enum": [
        "running",
        "stopped",
        "archived",
        "unknown"
      ],
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "status",
      "required": false
    },
    {
      "name": "rank",
      "type": "int",
      "label_zh": "星级",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "summary",
      "type": "str",
      "label_zh": "摘要",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "notes",
      "type": "str",
      "label_zh": "备注",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "pin_x",
      "type": "int",
      "label_zh": "固定 X 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "pin_y",
      "type": "int",
      "label_zh": "固定 Y 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "aliases",
      "type": "str_list",
      "label_zh": "别名",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "aliases",
      "required": false
    }
  ],
  "Project": [
    {
      "name": "name",
      "type": "str",
      "label_zh": "项目名",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "",
      "required": true
    },
    {
      "name": "status",
      "type": "str",
      "label_zh": "状态",
      "group": "business",
      "long": false,
      "enum": [
        "active",
        "archived",
        "paused",
        "planned",
        "external"
      ],
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "status",
      "required": false
    },
    {
      "name": "project_kind",
      "type": "str",
      "label_zh": "项目类型",
      "group": "business",
      "long": false,
      "enum": [
        "deployment",
        "standalone",
        "orchestration",
        "topic",
        "asset"
      ],
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "",
      "required": false
    },
    {
      "name": "rank",
      "type": "int",
      "label_zh": "星级",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "summary",
      "type": "str",
      "label_zh": "摘要",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "notes",
      "type": "str",
      "label_zh": "备注",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "pin_x",
      "type": "int",
      "label_zh": "固定 X 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "pin_y",
      "type": "int",
      "label_zh": "固定 Y 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "aliases",
      "type": "str_list",
      "label_zh": "别名",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "aliases",
      "required": false
    }
  ],
  "Issue": [
    {
      "name": "name",
      "type": "str",
      "label_zh": "名称",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "",
      "required": true
    },
    {
      "name": "status",
      "type": "str",
      "label_zh": "状态",
      "group": "business",
      "long": false,
      "enum": [
        "open",
        "fixed",
        "workaround",
        "wontfix",
        "invalid",
        "by_design",
        "unfixed",
        "archived"
      ],
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "status",
      "required": false
    },
    {
      "name": "rank",
      "type": "int",
      "label_zh": "星级",
      "group": "business",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "summary",
      "type": "str",
      "label_zh": "摘要",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "notes",
      "type": "str",
      "label_zh": "备注",
      "group": "business",
      "long": true,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "markdown",
      "required": false
    },
    {
      "name": "pin_x",
      "type": "int",
      "label_zh": "固定 X 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "pin_y",
      "type": "int",
      "label_zh": "固定 Y 坐标",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": false,
      "fmt": "int",
      "required": false
    },
    {
      "name": "aliases",
      "type": "str_list",
      "label_zh": "别名",
      "group": "meta",
      "long": false,
      "enum": null,
      "suggest": null,
      "readonly": false,
      "searchable": true,
      "fmt": "aliases",
      "required": false
    }
  ]
}

export const STATUS_SPECS: Record<string, StatusSpec> = {
  "Core": {
    "values": [
      "active"
    ],
    "groups": {
      "active": [
        "active"
      ],
      "resolved": [],
      "archived": []
    }
  },
  "Server": {
    "values": [
      "online",
      "offline",
      "archived",
      "limited",
      "unknown"
    ],
    "groups": {
      "active": [
        "online",
        "limited"
      ],
      "resolved": [
        "offline",
        "unknown"
      ],
      "archived": [
        "archived"
      ]
    }
  },
  "Service": {
    "values": [
      "running",
      "stopped",
      "archived",
      "unknown"
    ],
    "groups": {
      "active": [
        "running"
      ],
      "resolved": [
        "stopped",
        "unknown"
      ],
      "archived": [
        "archived"
      ]
    }
  },
  "Project": {
    "values": [
      "active",
      "archived",
      "paused",
      "planned",
      "external"
    ],
    "groups": {
      "active": [
        "active",
        "planned",
        "paused",
        "external"
      ],
      "resolved": [],
      "archived": [
        "archived"
      ]
    }
  },
  "Issue": {
    "values": [
      "open",
      "fixed",
      "workaround",
      "wontfix",
      "invalid",
      "by_design",
      "unfixed",
      "archived"
    ],
    "groups": {
      "active": [
        "open",
        "unfixed"
      ],
      "resolved": [
        "fixed",
        "workaround",
        "wontfix",
        "invalid",
        "by_design"
      ],
      "archived": [
        "archived"
      ]
    }
  }
}

export const COLOR_TOKENS: Record<string, string> = {
  "Core": "type-core",
  "Server": "type-server",
  "Service": "type-service",
  "Project": "type-project",
  "Issue": "type-issue"
}

export const REL_STYLE_TOKENS: Record<string, string> = {
  "ORBITS": "rel-orbits",
  "DEPENDS_ON": "rel-depends-on",
  "AFFECTS": "rel-affects",
  "HAS_ASSET": "rel-has-asset"
}
