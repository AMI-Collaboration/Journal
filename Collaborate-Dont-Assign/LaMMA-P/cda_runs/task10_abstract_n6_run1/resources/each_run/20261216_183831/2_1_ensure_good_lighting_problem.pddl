(define (problem ensure_good_lighting_problem)
  (:domain robot6)
  (:objects
    robot6 - robot
    lamp - object
    bedroom - object
  )
  (:init
    (at robot6 lamp)
    (not (switch-on robot6 lamp))
    (inaction robot6)
  )
  (:goal
    (and
      (switch-on robot6 lamp)
    )
  )
)