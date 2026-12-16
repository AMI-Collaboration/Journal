(define (problem secure_bedroom_problem)
  (:domain robot6)
  (:objects
    robot6 - robot
    loose_items - object
    furniture - object
    bedroom - object
  )
  (:init
    (at robot6 bedroom)
    (inaction robot6)
  )
  (:goal
    (and
      (secured-items loose_items)
      (secured-items furniture)
    )
  )
)