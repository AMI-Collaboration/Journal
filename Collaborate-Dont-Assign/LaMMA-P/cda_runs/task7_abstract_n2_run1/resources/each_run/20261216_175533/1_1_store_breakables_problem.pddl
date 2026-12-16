(define (problem store_breakables_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    Vase - object
    Statue - object
    Table - object
    Shelf - object
    Cabinet - object
    LivingRoom - object
  )
  (:init
    (at robot2 LivingRoom)
    (at-location Vase Table)
    (at-location Statue Shelf)
  )
  (:goal
    (and
      ;; Assuming stored-safely is defined in your domain.
      (stored-safely robot2 Vase Cabinet)
      (stored-safely robot2 Statue Cabinet)
    )
  )
)