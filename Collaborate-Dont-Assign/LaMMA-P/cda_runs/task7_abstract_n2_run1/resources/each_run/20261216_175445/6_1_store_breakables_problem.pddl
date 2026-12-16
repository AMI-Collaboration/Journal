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
    (inaction robot2)
  )
  (:goal
    (and
      (stored-safely robot2 Vase Cabinet)
      (stored-safely robot2 Statue Cabinet)
    )
  )
)