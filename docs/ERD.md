# Entity relationship diagram

![ERD](erd.png)

```mermaid
erDiagram
    CATEGORY ||--o{ PRODUCT : groups
    SUPPLIER |o--o{ PRODUCT : supplies
    SUPPLIER ||--o{ PURCHASE_ORDER : receives
    WAREHOUSE ||--o{ STOCK_LOCATION : contains
    PRODUCT ||--o{ REORDER_RULE : has
    WAREHOUSE ||--o{ REORDER_RULE : has
    PURCHASE_ORDER ||--o{ PURCHASE_ORDER_LINE : contains
    PRODUCT ||--o{ PURCHASE_ORDER_LINE : ordered_in
    PRODUCT ||--o{ STOCK_MOVEMENT : moves
    STOCK_LOCATION |o--o{ STOCK_MOVEMENT : source
    STOCK_LOCATION |o--o{ STOCK_MOVEMENT : destination
    PURCHASE_ORDER_LINE |o--o{ STOCK_MOVEMENT : received_by
    USER |o--o{ STOCK_MOVEMENT : posts

    CATEGORY { bigint id PK
        string name UK }
    SUPPLIER { bigint id PK
        string name UK
        string contact_name
        string email
        string phone }
    WAREHOUSE { bigint id PK
        string code UK
        string name
        string address }
    STOCK_LOCATION { bigint id PK
        bigint warehouse_id FK
        string code "unique per warehouse"
        string description }
    PRODUCT { bigint id PK
        string sku UK
        string name
        bigint category_id FK
        bigint supplier_id FK
        string unit
        decimal cost_price
        decimal reorder_level
        bool allow_negative
        bool is_active }
    REORDER_RULE { bigint id PK
        bigint product_id FK
        bigint warehouse_id FK
        decimal level }
    PURCHASE_ORDER { bigint id PK
        bigint supplier_id FK
        string status
        date expected_date
        string notes
        datetime created_at }
    PURCHASE_ORDER_LINE { bigint id PK
        bigint order_id FK
        bigint product_id FK
        decimal quantity
        decimal unit_cost }
    STOCK_MOVEMENT { bigint id PK
        string type
        bigint product_id FK
        bigint source_id FK
        bigint destination_id FK
        decimal quantity
        decimal unit_cost
        string reference
        string note
        bigint po_line_id FK
        bigint created_by_id FK
        datetime created_at }
    BACKGROUND_TASK { bigint id PK
        string name
        json payload
        string status
        int attempts
        int max_attempts
        datetime run_after
        text log }
```

`StockMovement` is append-only and remains the source of truth for quantities. PostgreSQL indexes
cover `(product, source)`, `(product, destination)`, `created_at`, and `(product, created_at)` for
balance replay and product audit timelines. The Admin, Warehouse staff, and Viewer roles use Django
Groups; they do not introduce a second inventory or identity table.
